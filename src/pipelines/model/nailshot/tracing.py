"""Langfuse 로 모델 실행 기록을 팀과 공유해요 (숫자만).

기록 범위 (팀 결정):
  모델 이름 · 토큰 · 걸린 시간 · 비용 · 오류만 남겨요. 프롬프트 · 사진 · 답변 내용은 Langfuse 에 넘기지 않고,
  혹시 들어가도 '[기록 안 함]' 으로 지워요 (mask). 실험 사진에 실제 매장 사진이 섞여 있어서요.
  mask 보다 먼저 사진을 따로 올리는 Langfuse media upload 도 꺼요 (LANGFUSE_MEDIA_UPLOAD_ENABLED=false).

켜지는 조건: .env 에 LANGFUSE_PUBLIC_KEY · LANGFUSE_SECRET_KEY 가 둘 다 있을 때 (tracing_on).
langfuse 패키지는 루트 requirements.txt 에 있지만, 키가 없는 환경(서비스 · 서빙)에서는 불러오지도 않아 아무것도 보내지 않아요.
서버 주소 = LANGFUSE_BASE_URL (팀: https://us.cloud.langfuse.com). Langfuse 패키지가 직접 읽어요.

보내는 것
  - OpenAI 호출 1번 = generation 1개 (record_call, openai_model 이 불러요): 모델 · 토큰 · 비용(prices.json) · 시간 · 오류
      OpenAI-image-edit (사진 생성 · 수정) · OpenAI-generation (luna 인식) · 인스타 게시물 작성 (광고 문구)
  - 생성 요청 1번 = trace 1개 (share_run): 세트마다 단계별 걸린 시간, 세트 비용 · 평가 · 검수 숫자(score)
    비용은 위 generation 에만 넣어요. 여기에도 넣으면 Langfuse 비용 합계가 두 번 더해져요.
flush() 로 기다리지 않아요: Langfuse 패키지가 백그라운드에서 보내서 생성 응답이 늦어지지 않아요."""
import contextvars
import os
import threading
import time
from contextlib import contextmanager

HIDDEN = "[기록 안 함]"

_lock = threading.Lock()
_client = None
_call_name = contextvars.ContextVar("langfuse_call_name", default=None)


def drop_content(*, data, **kwargs):
    """Langfuse 기록에서 프롬프트 · 사진 · 답변 내용을 지워요. 모델 · 토큰 · 시간 · 비용 숫자는 남아요."""
    return HIDDEN


def tracing_on():
    """키가 있으면 True."""
    return bool(os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY"))


def langfuse_client():
    """마스크를 넣은 Langfuse 클라이언트 (프로세스에 1개) 또는 None (키가 없을 때 - 서비스 · 서빙)."""
    global _client
    if not tracing_on():
        return None
    with _lock:
        if _client is None:
            # Langfuse 는 mask 를 적용하기 전에 입력 속 base64 사진을 찾아 따로 올려요(media upload).
            # 화면에는 '[기록 안 함]' 으로 보여도 매장 사진이 Langfuse 에 저장되므로 꺼요. 클라이언트를 만들기 전에 정해야 해요.
            os.environ["LANGFUSE_MEDIA_UPLOAD_ENABLED"] = "false"
            from langfuse import Langfuse     # 키가 있을 때만 불러와요
            _client = Langfuse(mask=drop_content)
        return _client


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _warn(what, e):
    print(f"  ! Langfuse 에 {what} 기록을 보내지 못했어요 (생성에는 영향 없음): {type(e).__name__}: {e}")


@contextmanager
def call_name(name):
    """이 안에서 부르는 OpenAI 호출의 Langfuse 이름을 바꿔요 (예: 인스타 게시물 작성).
    호출 함수의 인자를 늘리지 않으려고 이렇게 해요 (서빙 테스트의 가짜 모델도 그대로 동작)."""
    token = _call_name.set(name)
    try:
        yield
    finally:
        _call_name.reset(token)


class _Call:
    """record_call 이 감싸는 generation 1개. Langfuse 가 실패해도 예외를 밖으로 내지 않아요."""

    def __init__(self, name, model):
        self.name, self.gen = _call_name.get() or name, None
        lf = langfuse_client()
        if lf is not None:
            self._safe(lambda: setattr(self, "gen", lf.start_observation(
                name=self.name, as_type="generation", model=model)))

    def _safe(self, fn):
        try:
            fn()
        except Exception as e:
            _warn(self.name, e)

    def __call__(self, tokens_in, tokens_out, usd):
        """토큰 · 비용 기록 (usd 가 None 이면 비용은 비워요)."""
        if self.gen is None:
            return
        usage = {k: int(v) for k, v in (("input", tokens_in), ("output", tokens_out)) if _num(v)}
        self._safe(lambda: self.gen.update(usage_details=usage or None,
                                           cost_details={"total": float(usd)} if _num(usd) else None))

    def failed(self, e):
        if self.gen is not None:
            self._safe(lambda: self.gen.update(level="ERROR", status_message=f"{type(e).__name__}: {str(e)[:300]}"))

    def end(self):
        if self.gen is not None:
            self._safe(self.gen.end)


@contextmanager
def record_call(name, model):
    """OpenAI 호출 1번을 감싸요 -> generation 1개 (걸린 시간은 감싼 구간).
        with record_call("OpenAI-image-edit", model) as rec:
            r = client.images.edit(...)
            rec(입력 토큰, 출력 토큰, usd 또는 None)
    입력 · 출력은 넣지 않아요. 호출이 실패하면 ERROR 와 오류 메시지만 남기고 예외는 그대로 올려요.
    키가 없거나 Langfuse 가 실패해도 호출은 그대로 진행돼요."""
    call = _Call(name, model)
    try:
        yield call
    except Exception as e:
        call.failed(e)
        raise
    finally:
        call.end()


def _end(obs, seconds):
    """보고서는 끝난 뒤에 보내서 시작 시각은 지금이에요. 길이만 실제 걸린 시간으로 맞춰요."""
    obs.end(end_time=time.time_ns() + int(float(seconds or 0) * 1e9))


def _step_obs(parent, s):
    """보고서 '단계별 비용·시간' 한 줄 -> span 1개 (단계 이름 · 걸린 시간). 비용은 호출 generation 에 있어요."""
    _end(parent.start_observation(name=s["단계"], as_type="span"), s.get("걸린 시간(초)"))


def _scores(root, summary):
    """요약의 [평가] · [검수] 숫자 + 총 비용 · 시간 -> trace 점수 (실행끼리 비교 · 그래프용)."""
    for k, v in summary.items():
        keep = str(k).startswith(("[평가]", "[검수]")) or k in ("총 비용(USD)", "총 걸린 시간(초)")
        if keep and _num(v):
            root.score_trace(name=str(k), value=float(v))


def _failed(it):
    st = str(it.get("상태") or "")
    return st.startswith("실패") or st.startswith("오류")


def send_run(lf, report_id, summary, items, steps):
    """생성 요청 1번 -> trace 1개. 입력 · 출력(사진 · 글)은 보내지 않아요."""
    root = lf.start_observation(name=f"nailshot 실험 {report_id}", as_type="span")
    for it in items:
        n = it.get("세트")
        sp = root.start_observation(name=f"세트 {n}", as_type="span")
        for s in steps:
            if s.get("세트") == n:
                _step_obs(sp, s)
        if _num(it.get("세트 비용(USD)")):
            sp.score(name="세트 비용(USD)", value=float(it["세트 비용(USD)"]))
        if _failed(it):                                # 오류는 남겨요 (팀 결정)
            sp.update(level="ERROR", status_message=str(it.get("상태"))[:300])
        _end(sp, it.get("총 걸린 시간(초)"))
    for s in steps:
        if s.get("세트") == "전체":                  # 세트 나누기 · 가격 읽기처럼 사진 전체에 한 번
            _step_obs(root, s)
    _scores(root, summary)
    _end(root, summary.get("총 걸린 시간(초)"))


def share_run(report_id, summary, items, steps):
    """켜져 있으면 보내요. 실패해도 생성 결과 · 엑셀 보고서에는 영향 없어요."""
    lf = langfuse_client()
    if lf is None:
        return
    try:
        send_run(lf, report_id, summary, items, steps)
        print(f"  Langfuse 로 실행 숫자 기록 보내는 중: nailshot 실험 {report_id}")
    except Exception as e:
        _warn("실행", e)
