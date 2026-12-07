"""nailshot_scenes_202612070726 1 · 2번 장면 문제 수정 테스트 (OpenAI 호출 없음).
A. 아주 세로로 긴 레퍼런스(868x1811)는 손톱이 모두 들어가게 먼저 잘라요 (늘인 줄무늬 40% -> 10% 이하).
B. 디자인 인식이 'No clear part' 라고 썼지만 세트 확인이 투명 바탕으로 쟀으면 잰 값으로.
C. 디자인 인식 모양(squoval)과 세트 확인 모양(round)이 다른 갈래면 모양 이름으로 못 박지 않아요."""

import os
import sys

from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src", "pipelines", "model"))

from nailshot.prompt_text import measured_clear_tips, reconcile_set_checks, shape_conflict, tip_shape_text  # noqa: E402
from nailshot.scene_fit import fit_scene  # noqa: E402

# 블랙체리 와인 네일 클로즈업-3.png (hand_fingers.json) 의 보이는 손톱 4개 (검지 · 중지 · 약지 · 새끼)
GEO = {2: {"tip": (0.2795, 0.4972), "base": (0.7376, 0.4842), "w": 0.166},
       3: {"tip": (0.086, 0.5609), "base": (0.4546, 0.5841), "w": 0.15},
       4: {"tip": (0.0424, 0.6838), "base": (0.398, 0.7279), "w": 0.15},
       5: {"tip": (0.3988, 0.9871), "base": (0.6041, 0.9864), "w": 0.12}}
HANDS = [{"side": "left", "nails": {k: ((g["tip"][0] + g["base"][0]) / 2, (g["tip"][1] + g["base"][1]) / 2)
                                    for k, g in GEO.items()}, "geo": GEO}]


def test_tall_reference_is_cropped_around_nails():
    scene = Image.new("RGB", (868, 1811))
    out, hands, note = fit_scene(scene, HANDS, 4, 5, 0.10)
    W, H = out.size
    assert W == 868 and H < 1811 and note
    pad = 1 - W / (H * 4 / 5)
    assert pad <= 0.10 + 1e-3, "늘일 부분은 최종 화면의 10% 이하"
    for g in hands[0]["geo"].values():
        for p in (g["tip"], g["base"]):
            assert 0 <= p[0] <= 1 and 0 <= p[1] <= 1, "자른 뒤에도 손톱은 모두 화면 안"
    old_y = GEO[2]["tip"][1] * 1811
    y0 = 1811 - H                                # 손톱이 아래쪽이라 아래에 붙여 잘라요
    assert abs(hands[0]["geo"][2]["tip"][1] * H - (old_y - y0)) < 1.5, "좌표도 자른 만큼 옮겨요"
    assert hands[0]["geo"][2]["w"] == GEO[2]["w"], "가로는 안 잘렸으니 폭 비율 그대로"


def test_close_ratio_or_setting_off_is_untouched():
    scene = Image.new("RGB", (1122, 1402))
    assert fit_scene(scene, HANDS, 4, 5, 0.10)[0] is scene
    tall = Image.new("RGB", (868, 1811))
    assert fit_scene(tall, HANDS, 4, 5, 0.0)[0] is tall, "0 = 예전처럼 늘이기만"
    assert fit_scene(tall, [], 4, 5, 0.10)[0] is tall, "손톱 좌표가 없으면 그대로"


def test_wide_reference_crops_sides_and_scales_width():
    hands = [{"side": "right", "nails": {2: (0.5, 0.5)},
              "geo": {2: {"tip": (0.45, 0.4), "base": (0.55, 0.6), "w": 0.05}}}]
    out, h2, _ = fit_scene(Image.new("RGB", (2000, 800)), hands, 4, 5, 0.10)
    assert out.height == 800 and out.width < 2000
    assert abs(h2[0]["geo"][2]["w"] - 0.05 * 2000 / out.width) < 1e-9


class Tip:
    def __init__(self, x):
        self.info = {"set_x": x}


TIPS = [Tip(x) for x in (0.2, 0.35, 0.5, 0.65, 0.8)]
TIPS_EN = ["No clear part; free edge to cuticle: glossy, solid muted sage-green."] * 3 + [
    "No clear part; free edge to cuticle: reflective silver-gray metallic base with two fine black looping squiggles.",
    "No clear part; free edge to cuticle: glossy, solid muted sage-green."]
LAYOUTS = {"layouts": [(x, [{"what": "solid sage green", "fe": 0, "fe_end": 100}]) for x in (0.2, 0.35, 0.5)] + [
    (0.65, [{"what": "clear transparent base", "fe": 0, "fe_end": 100},
            {"what": "black abstract line art", "fe": 53, "fe_end": 93}]),
    (0.8, [{"what": "solid sage green", "fe": 0, "fe_end": 100}])]}


def test_clear_base_from_set_check_wins():
    te, fixed = measured_clear_tips(TIPS_EN, TIPS, LAYOUTS)
    assert fixed == [3]
    assert te[3].startswith("Clear transparent glossy base (0-100%, measured on the tip photo)")
    assert "No clear part" not in te[3] and "metallic base" not in te[3] and "black looping squiggles" in te[3]
    assert te[:3] == TIPS_EN[:3] and te[4] == TIPS_EN[4], "투명이 아닌 팁은 그대로"


def test_small_clear_dot_is_not_a_clear_base():
    lay = {"layouts": [(0.65, [{"what": "clear rhinestone", "fe": 40, "fe_end": 50}])]}
    assert measured_clear_tips(TIPS_EN[3:4], TIPS[3:4], lay)[1] == []


def test_shape_conflict_uses_tip_outline_text():
    an = {"nail_shape": "squoval", "set_nail_shape": "round"}
    assert shape_conflict(an)
    t = tip_shape_text(an, [])
    assert "SQUOVAL" not in t and "copy the free-edge outline of each tip image" in t
    for ok in ({"nail_shape": "oval", "set_nail_shape": "round"}, {"nail_shape": "squoval", "set_nail_shape": "square"},
               {"nail_shape": "squoval"}):
        assert not shape_conflict(ok)
    assert "SQUOVAL" in tip_shape_text({"nail_shape": "squoval", "set_nail_shape": "square"}, [])


def test_reconcile_notes_for_report():
    an, notes = reconcile_set_checks({"tips_en": TIPS_EN, "nail_shape": "squoval"}, TIPS,
                                     dict(LAYOUTS, luna_shape="round", shape="round"))
    assert notes["투명 바탕 보정(세트 확인 값)"] == "ring finger"
    assert "squoval" in notes["팁 모양 판단 다름"] and an["set_nail_shape"] == "round"
    an2, notes2 = reconcile_set_checks({"tips_en": TIPS_EN[:3], "nail_shape": "oval"}, TIPS[:3],
                                       {"layouts": LAYOUTS["layouts"][:3], "shape": "round"})
    assert notes2 == {} and an2["tips_en"] == TIPS_EN[:3]
