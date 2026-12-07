"""B: 팁 가로 위치를 사진에서 재서 보정 (check_row) + A: 방향 고정 동그란 사진에도 원본 세트 사진(입체 장식 모양 전용) 테스트.
OpenAI 호출 없음."""

import os
import random
import sys
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src", "pipelines", "model"))

from nailshot.guide_gen import GuideMixin  # noqa: E402
from nailshot.tip_row import check_row  # noqa: E402

W, H, TOP, BOT, TW = 283, 122, 36, 109, 40
TRUE_X = [0.19, 0.35, 0.51, 0.67, 0.83]


def tip_row_image(seed=3, square=False):
    """작은 회색 바탕 위 은색 글리터 팁 5개 (42.png 2번 세트 크기, 둥근 팁 = 타원) -> 사진"""
    rnd = random.Random(seed)
    img = Image.new("RGB", (W, H), (200, 200, 202))
    d = ImageDraw.Draw(img)
    for x in TRUE_X:
        cx = x * W
        box = (cx - TW / 2, TOP, cx + TW / 2, BOT)
        if square:
            d.rectangle(box, fill=(225, 226, 232))
        else:
            d.ellipse(box, fill=(225, 226, 232))
        for _ in range(160):                           # 글리터 (팁 가운데 쪽에만)
            px, py = rnd.uniform(cx - TW / 4, cx + TW / 4), rnd.uniform(TOP + 12, BOT - 12)
            v = rnd.choice((150, 255))
            d.point((px, py), fill=(v, v, v + 5))
    return img


def hints(xs):
    xs = [x * W for x in xs]
    return {"pts": [(x, (TOP + BOT) / 2) for x in xs], "ends": [(x, BOT) for x in xs],
            "bases": [(x, TOP) for x in xs], "wids": [TW * 0.95] * 5, "len": BOT - TOP}


FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "set42_2_upright.png")
# 수집한 사진(42.png)에서 자른 것이라 공개 레포에 올리지 않아요 (규칙 1.4). 사진이 있는 PC 에서만 돌아요
needs_real_photo = pytest.mark.skipif(not os.path.exists(FIXTURE), reason="실제 세트 사진(로컬 전용)이 없어요")
REAL_X = [0.21, 0.35, 0.51, 0.67, 0.83]      # 이 세트의 실제 팁 가운데 (제대로 잘린 실행에서 확인)


def real_hints(xs, top=31, bot=108):
    img = Image.open(FIXTURE)
    w = img.size[0]
    px = [x * w for x in xs]
    return img, {"pts": [(x, (top + bot) / 2) for x in px], "ends": [(x, bot) for x in px],
                 "bases": [(x, top) for x in px], "wids": [0.14 * w] * 5, "len": bot - top}


@needs_real_photo
def test_stretched_luna_spacing_is_fixed_on_real_set():
    """이번 문제 그대로: 42.png 2번 세트에서 luna 가 간격을 넓게 잡은 실행 (0.22 ~ 0.88, 새끼 팁이 1/3 비켜 잘림)"""
    img, h = real_hints([0.22, 0.38, 0.54, 0.71, 0.88])
    h2, note = check_row(img, h)
    assert note and "[가로]" in note and "4개 -> 5개" in note
    got = [p[0] / img.size[0] for p in h2["pts"]]
    assert all(abs(g - t) < 0.025 for g, t in zip(got, REAL_X)), got
    assert [e[0] for e in h2["ends"]] == [p[0] for p in h2["pts"]], "손톱 끝 · 뿌리도 같이 옮겨요"


@needs_real_photo
def test_correct_real_positions_stay():
    img, h = real_hints([0.20, 0.36, 0.51, 0.67, 0.83])
    h2, note = check_row(img, h)
    assert h2["pts"] == h["pts"] and "[가로]" not in (note or "")


@pytest.mark.parametrize("square", [False, True])
@pytest.mark.parametrize("xs", [[0.22, 0.38, 0.54, 0.71, 0.88], TRUE_X, [0.16, 0.32, 0.48, 0.64, 0.80]])
def test_all_tips_measured_means_no_change(square, xs):
    """위아래 확인이 팁을 모두 믿을 만하게 재면 가로 위치는 건드리지 않아요 (옆이 곧은 팁 포함 - 나빠지는 일 없음)"""
    h = hints(xs)
    h2, _ = check_row(tip_row_image(square=square), h)
    assert h2["pts"] == h["pts"]


class Guide(GuideMixin):
    def __init__(self, lock=True, on=True):
        self.a = SimpleNamespace(settings={"banner": {"guide_lock_direction": lock, "guide_ornament_original": on,
                                                      "guide_original_ratio": 0, "guide_ornament_original_ratio": 0}})


ORN = {"tip_ornaments": [{"tip": 4, "detail": "pearl star", "raised": True, "start_pct": 34, "end_pct": 78}]}
DESIGN = Image.new("RGB", (283, 122), (200, 200, 200))


def test_locked_guide_sends_original_for_ornaments_only():
    text, orig = Guide()._guide_original(ORN, [1, 2, 3, 4, 5], DESIGN, {})
    assert orig and orig[0] == "original_tip_set.png"
    assert "DIRECTION LOCK" in text and "3D ORNAMENT SOURCE: image 7" in text
    assert "ring finger nail" in text and "never take any direction" in text


def test_locked_guide_without_ornaments_sends_nothing():
    plain = {"tip_ornaments": [{"tip": 2, "detail": "painted star", "raised": False}]}
    text, orig = Guide()._guide_original(plain, [1, 2, 3, 4, 5], DESIGN, {})
    assert orig is None and "3D ORNAMENT SOURCE" not in text
    text, orig = Guide(on=False)._guide_original(ORN, [1, 2, 3, 4, 5], DESIGN, {})
    assert orig is None, "guide_ornament_original: false = 예전처럼 안 보내요"
