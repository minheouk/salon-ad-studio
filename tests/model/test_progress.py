"""생성 진행률(Progress) 테스트. 시간은 가짜 시계로 돌려서 기다리지 않는다."""

import sys
from pathlib import Path

MODEL_DIR = Path(__file__).resolve().parents[2] / "src" / "pipelines" / "model"
if str(MODEL_DIR) not in sys.path:
    sys.path.append(str(MODEL_DIR))

from nailshot import progress as P  # noqa: E402


def make(monkeypatch, concurrency=2):
    clock = {"now": 1000.0}
    monkeypatch.setattr(P.time, "monotonic", lambda: clock["now"])
    events = []
    tracker = P.Progress(lambda *e: events.append(e), concurrency)
    return tracker, events, clock


def percents(events):
    return [e[0] for e in events]


# 단계를 거치며 진행률은 줄지 않고, 끝나면 100%다.
def test_percent_never_goes_down_and_ends_at_100(monkeypatch):
    tracker, events, clock = make(monkeypatch)
    tracker.phase("splitting", 2, "세트 나누는 중")
    tracker.phase("tips", 10, "팁 나누는 중")
    tracker.start_items(4)
    for i in range(4):
        tracker.item_step(i, "applying")
    clock["now"] += 500                 # 예상보다 오래 걸려도
    tracker.tick()
    tracker.phase("splitting", 2, "늦게 온 단계")   # 늦게 온 낮은 값도 내리지 않는다
    for i in range(4):
        tracker.item_done(i)
    tracker.finish(4, 4)

    assert percents(events) == sorted(percents(events))
    assert events[-1] == (100, "done", "4장 중 4장 완성", 4, 4)


# 생성 중에 시간이 지나면 진행률이 오르지만, 끝나기 전에는 결과 구간의 95%를 넘지 않는다.
def test_time_moves_percent_but_stops_before_done(monkeypatch):
    tracker, events, clock = make(monkeypatch)
    tracker.start_items(2)
    tracker.item_step(0, "applying")
    first = events[-1][0]
    clock["now"] += P.SECONDS_PER_ROUND / 2
    tracker.tick()
    assert events[-1][0] > first
    clock["now"] += 10_000
    tracker.tick()
    cap = int(P.ITEMS_START + (P.ITEMS_END - P.ITEMS_START) * P.TIME_CAP)
    assert events[-1][0] == cap


# 실패한 결과도 끝난 수에 들어가고, 실제로 끝난 비율이 시간 예상보다 앞서면 그쪽을 쓴다.
def test_done_count_includes_failures_and_leads_time(monkeypatch):
    tracker, events, _ = make(monkeypatch)
    tracker.start_items(2)
    tracker.item_done(0)                # 실패든 성공이든 work() 가 끝나면 부른다
    assert events[-1][3:] == (1, 2)
    assert events[-1][0] == int(P.ITEMS_START + (P.ITEMS_END - P.ITEMS_START) / 2)
    assert events[-1][2].startswith("1/2장 완료")
    tracker.item_done(1)
    assert events[-1] == (P.ITEMS_END, "applying", "2장 모두 끝 · 마무리하는 중", 2, 2)


# 바뀐 게 없으면 같은 이벤트를 다시 보내지 않는다 (몇 초마다 tick 해도 큐가 쌓이지 않게).
def test_same_state_is_not_sent_twice(monkeypatch):
    tracker, events, _ = make(monkeypatch)
    tracker.start_items(3)
    tracker.tick()
    tracker.tick()
    assert len(events) == 1
