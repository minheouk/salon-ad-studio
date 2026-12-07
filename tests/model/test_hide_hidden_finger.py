"""장면에 없는 손가락(예: 엄지) 디자인을 동그란 사진 · 원본 세트 사진에서 회색으로 덮는 테스트 (OpenAI 호출 없음).
문제: 엄지가 안 보이는 장면에서 엄지 캐릭터가 검지에 들어갔어요 (nailshot_scenes_202612070354 2번)."""

import os
import sys
from types import SimpleNamespace

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src", "pipelines", "model"))

from nailshot.images import HIDE_TIP_GREY, clean_set_photo  # noqa: E402
from nailshot.scene_gen import SceneMixin  # noqa: E402
from nailshot.scene_guide import HIDE_GREY, hidden_refs_text, hide_fingers  # noqa: E402


# 동그란 사진 JSON(reference/hand_fingers.json 실버 콤팩트-1)과 같은 자리: 엄지 · 검지
GEO = {1: {"tip": (0.331, 0.58), "base": (0.142, 0.517), "w": 0.142},
       2: {"tip": (0.419, 0.326), "base": (0.501, 0.202), "w": 0.11}}


def colorful(w=400, h=500):
    rng = np.random.default_rng(0)
    return Image.fromarray(rng.integers(0, 255, (h, w, 3), dtype=np.uint8))


def px(img, p):
    return np.array(img)[int(p[1] * img.height), int(p[0] * img.width)]


def test_hidden_thumb_is_grey_in_worn_photo_and_index_stays():
    img = colorful()
    out = hide_fingers(img, GEO, [1])
    mid = ((0.331 + 0.142) / 2, (0.58 + 0.517) / 2)
    longer = (0.331 + 0.5 * (0.331 - 0.142), 0.58 + 0.5 * (0.58 - 0.517))   # 늘어난 팁 끝 쪽도 덮어요
    assert tuple(px(out, mid)) == HIDE_GREY and tuple(px(out, longer)) == HIDE_GREY
    idx_mid = ((0.419 + 0.501) / 2, (0.326 + 0.202) / 2)
    assert (px(out, idx_mid) == px(img, idx_mid)).all(), "보이는 손가락(검지)은 그대로"
    assert hide_fingers(img, GEO, []) is img and hide_fingers(img, GEO, [3]) is img, "덮을 게 없으면 그대로"


def tip_set_image(w=283, h=122):
    """팁 5개 세트 사진 (팁마다 다른 색 타원)"""
    from PIL import ImageDraw
    img = Image.new("RGB", (w, h), (230, 230, 230))
    d = ImageDraw.Draw(img)
    for x, c in zip([0.21, 0.35, 0.51, 0.67, 0.83], [(240, 240, 255), (120, 150, 230), (90, 90, 100),
                                                      (250, 250, 250), (150, 160, 200)]):
        d.ellipse((x * w - 18, 0.2 * h, x * w + 18, 0.85 * h), fill=c)
    return img


def set_hints(img):
    W, H = img.size
    xs = [0.21, 0.35, 0.51, 0.67, 0.83]
    return {"ends": [(x * W, 0.15 * H) for x in xs], "bases": [(x * W, 0.9 * H) for x in xs], "wids": [0.13 * W] * 5}


def test_set_photo_hides_only_that_tip_and_keeps_its_place():
    st = tip_set_image()
    h = set_hints(st)
    plain, grey = clean_set_photo(st, h), clean_set_photo(st, h, [1])
    assert plain.size == grey.size, "자리 · 크기는 그대로 (왼쪽에서 n번째 세기가 안 바뀌어요)"
    a, b = np.array(plain).astype(int), np.array(grey).astype(int)
    W = plain.width
    xs = [round(x * W) for x in np.linspace(0.13, 0.9, 5)]   # 잘린 사진에서 대략 팁 1~5 가운데
    cy = plain.height // 2
    assert tuple(b[cy, xs[0] - 3]) == HIDE_TIP_GREY, "1번(엄지) 팁은 회색 팁 모양"
    for x in xs[2:]:
        assert (a[cy, x] == b[cy, x]).all(), "다른 팁은 그대로"
    assert (np.array(clean_set_photo(st, h, ())) == a).all()


def test_prompt_text_explains_the_blanks():
    t = hidden_refs_text([1], "image 3", "image 4")
    assert "the thumb is not in image 1" in t and "worn example (image 3) and its tip in image 4 are covered" in t
    assert "counted from the left WITH the grey blank" in t
    t2 = hidden_refs_text([1, 2], "image 3", None)
    assert "the thumb and index finger are not" in t2 and "their nails in the worn example (image 3) are" in t2
    assert "counted" not in t2
    assert hidden_refs_text([], "image 3", "image 4") == "" and hidden_refs_text([1], None, None) == ""


def sp_for(fingers, on=True):
    return SimpleNamespace(tips_all=[None] * 5, tip_fingers=fingers, bn={"scene_hide_hidden": on}, worn=colorful(),
                           guide={"geo": GEO}, worn_sent=None, hidden=[], orig_grey=False)


def test_scene_hides_fingers_missing_from_the_scene_json():
    sp = sp_for([2, 3, 4, 5])
    sp.worn_sent = sp.worn
    asked = []
    out = SceneMixin._hide_hidden(sp, "design", lambda hide: asked.append(list(hide)) or "grey design")
    assert sp.hidden == [1] and asked == [[1]] and out == "grey design" and sp.orig_grey
    assert sp.worn_sent is not sp.worn, "장면에 보낼 동그란 사진만 덮어요 (결과 속 동그란 사진은 그대로)"


def test_nothing_hidden_when_all_visible_or_setting_off():
    for sp in (sp_for([1, 2, 3, 4, 5]), sp_for([2, 3, 4, 5], on=False)):
        sp.worn_sent = sp.worn
        out = SceneMixin._hide_hidden(sp, "design", lambda hide: "grey design")
        assert out == "design" and sp.hidden == [] and sp.worn_sent is sp.worn and not sp.orig_grey


def test_without_set_hints_only_worn_photo_is_hidden():
    sp = sp_for([2, 3, 4, 5])
    sp.worn_sent = sp.worn
    assert SceneMixin._hide_hidden(sp, "design", None) == "design"
    assert sp.hidden == [1] and not sp.orig_grey and sp.worn_sent is not sp.worn
