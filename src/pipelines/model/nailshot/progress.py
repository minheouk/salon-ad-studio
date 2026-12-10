"""생성 진행률 (0~100%). BannerJob 이 progress 이벤트로 내보내요.

  세트 나누기 0→10% · 팁 나누기 10→20% · 결과 만들기 20→99% · 끝 100%

결과 만들기는 이미지 1장에 2분 넘게 걸리고 중간 그림이 적어서, 끝난 장수만 세면 한참 멈춰 보여요.
그래서 지난 시간으로 예상치를 조금씩 올리고(구간의 95%까지), 실제로 끝난 장수가 더 앞서면 그쪽을 써요.
진행률은 절대 줄어들지 않아요.
"""
import math
import threading
import time

ITEMS_START, ITEMS_END = 20, 99
# 동시 요청 수(settings request.concurrency)만큼 함께 만들 때 한 차례 걸리는 시간(초).
# 2026-12-02 실험보고서: 12세트(동시 2) 약 600초, 1세트 약 146초
SECONDS_PER_ROUND = 110
TIME_CAP = 0.95
STEP_TEXT = {"analyzing": "디자인 인식 · 장면 사진 고르는 중", "applying": "장면 사진에 네일 입히는 중"}


class Progress:
    """emit(percent, stage, text, done, total) 로 바뀔 때마다 알려요. 여러 스레드가 함께 불러요."""

    def __init__(self, emit, concurrency):
        self.emit = emit
        self.concurrency = max(1, concurrency)
        self.lock = threading.Lock()
        self.percent = 0
        self.last = None
        self.total = 0
        self.done = 0
        self.steps = {}                 # 진행 중인 결과 번호 -> analyzing | applying
        self.started = None             # 결과 만들기를 시작한 시각

    def phase(self, stage, percent, text):
        """세트 나누기 · 팁 나누기처럼 전체에 하나뿐인 단계"""
        with self.lock:
            self._send(percent, stage, text)

    def start_items(self, total):
        with self.lock:
            self.total, self.started = total, time.monotonic()
            self._send_items()

    def item_step(self, i, step):
        with self.lock:
            self.steps[i] = step
            self._send_items()

    def item_done(self, i):
        """성공 · 실패 · 취소 모두 끝난 것으로 세요"""
        with self.lock:
            self.steps.pop(i, None)
            self.done += 1
            self._send_items()

    def tick(self):
        """시간이 지난 만큼 올려요 (BannerJob 이 몇 초마다 불러요)"""
        with self.lock:
            if self.started is not None and self.done < self.total:
                self._send_items()

    def finish(self, ok, total):
        with self.lock:
            self._send(100, "done", f"{total}장 중 {ok}장 완성")

    def _items_fraction(self):
        expected = SECONDS_PER_ROUND * math.ceil(self.total / self.concurrency)
        by_time = min(TIME_CAP, (time.monotonic() - self.started) / expected)
        return max(self.done / self.total, by_time)

    def _send_items(self):
        if self.done == self.total:
            self._send(ITEMS_END, "applying", f"{self.total}장 모두 끝 · 마무리하는 중")
            return
        stage = "applying" if "applying" in self.steps.values() else "analyzing"
        percent = ITEMS_START + (ITEMS_END - ITEMS_START) * self._items_fraction()
        self._send(percent, stage, f"{self.done}/{self.total}장 완료 · {STEP_TEXT[stage]}")

    def _send(self, percent, stage, text):
        self.percent = max(self.percent, int(percent))
        now = (self.percent, stage, text, self.done, self.total)
        if now != self.last:            # 같은 내용은 다시 보내지 않아요
            self.last = now
            self.emit(*now)
