"""여러 장 프롬프트 수정(edit_images) 테스트. OpenAI 대신 가짜 수정 함수를 써서 비용이 들지 않는다."""

import sys
import threading
import time
from pathlib import Path

MODEL_DIR = Path(__file__).resolve().parents[2] / "src" / "pipelines" / "model"
if str(MODEL_DIR) not in sys.path:
    sys.path.append(str(MODEL_DIR))

from nailshot.config import UserError  # noqa: E402
from nailshot.result_edit import edit_images  # noqa: E402

LATER = time.monotonic() + 60


def run(items, edit_one, workers=2, deadline=LATER, cancel=None):
    done = {}
    cancel = cancel or threading.Event()
    results = edit_images(items, edit_one, workers, deadline, lambda key, result: done.setdefault(key, result), cancel)
    assert done == results          # 끝난 사진은 모두 바로 알려준다
    return results


# 고른 사진만, 자기 사진과 자기 프롬프트로만 고치고, 결과는 사진 ID로 돌려준다.
def test_edits_only_selected_images_by_id():
    items = [("tip-1", "사진1", "배경 밝게"), ("tip-3", "사진3", "글자 넣기")]

    results = run(items, lambda image, prompt: f"{image}+{prompt}")

    assert results == {"tip-1": "사진1+배경 밝게", "tip-3": "사진3+글자 넣기"}


# 한 장이 실패해도 나머지 사진은 정상으로 끝난다.
def test_one_failure_does_not_stop_others():
    def edit_one(image, prompt):
        if image == "bad":
            raise UserError(400, "안전 필터", "CONTENT_POLICY")
        if image == "broken":
            raise RuntimeError("모르는 오류")
        return "ok"

    results = run([("a", "good", "p"), ("b", "bad", "p"), ("c", "broken", "p")], edit_one)

    assert results["a"] == "ok"
    assert results["b"].code == "CONTENT_POLICY"
    assert results["c"].code == "INTERNAL_ERROR"


# 429를 받으면 남은 사진은 시작하지 않는다.
def test_rate_limit_stops_starting_new_images():
    called = []

    def edit_one(image, prompt):
        called.append(image)
        raise UserError(429, "한도")

    results = run([("a", "1", "p"), ("b", "2", "p"), ("c", "3", "p")], edit_one, workers=1)

    assert called == ["1"]
    assert all(result.code == "RATE_LIMITED" for result in results.values())


# 마감이 지나면 비용이 드는 수정을 시작하지 않는다.
def test_past_deadline_starts_nothing():
    called = []

    results = run([("a", "1", "p"), ("b", "2", "p")], lambda image, prompt: called.append(image),
                  deadline=time.monotonic() - 1)

    assert called == []
    assert all(result.code == "UPSTREAM_TIMEOUT" for result in results.values())


# 한 장씩이 아니라 동시에 고친다. 한 장씩이면 두 번째 사진이 오지 않아 Barrier가 시간 초과로 깨진다.
def test_edits_images_at_the_same_time():
    both_started = threading.Barrier(2, timeout=5)

    def edit_one(image, prompt):
        both_started.wait()
        return "ok"

    assert run([("a", "1", "p"), ("b", "2", "p")], edit_one) == {"a": "ok", "b": "ok"}


# 중지를 누르면 새 사진은 시작하지 않고, 이미 고친 사진은 그대로 돌려준다.
def test_cancel_stops_starting_new_images_and_keeps_finished():
    cancel = threading.Event()

    def edit_one(image, prompt):
        cancel.set()            # 첫 사진을 고치는 중에 사용자가 중지를 누른다
        return "ok"

    results = run([("a", "1", "p"), ("b", "2", "p"), ("c", "3", "p")], edit_one, workers=1, cancel=cancel)

    assert results["a"] == "ok"
    assert results["b"].code == results["c"].code == "CANCELLED"
