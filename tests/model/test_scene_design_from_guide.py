"""레퍼런스 장면 = 동그란 사진만 (OpenAI 호출 없음).
동그란 사진 JSON 과 장면 JSON 으로 손가락을 짝 맞춘 조각만 디자인 출처. 원본 사진(팁 · 세트)은 아예 안 보내고,
원본 팁에서 읽은 디자인 글(모양 이름 · 무늬 구간 · 캐릭터 방향 · 장식)도 안 넣어요.
문제: nailshot_scenes_202612070756 1번 - 약지 리본을 동그란 사진처럼 안 그렸어요 (원본 팁 사진만 디자인 기준이었음)."""

import os
import sys
from types import SimpleNamespace

from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src", "pipelines", "model"))

from nailshot.prompt_text import ZONE_KINDS_3D, scene_fingers_text, scene_ref_text
from nailshot.scene_gen import SceneMixin
from nailshot.scene_guide import (
    GUIDE_ONLY_EN,
    GUIDE_SHAPE_EN,
    closeup_fingers_text,
    closeups_ref_text,
    finger_map_text,
    mark_closeup,
)

KIND = sorted(ZONE_KINDS_3D)[0]
WITH_3D = {"tip_3d_zones": [[{"fe": 30, "fe_end": 60, "side": "center", "kind": KIND}], [], [], [], []],
           "tips_en": ["thumb charm", "green", "green", "clear base with two black ribbon bows", "green"],
           "tip_zones": [None, None, None, "ring finger: clear base 0-100%, black ribbon bows 12-92%", None],
           "nail_shape": "squoval"}


def sp_for(strict=True, gi=3):
    tips = [Image.new("RGB", (60, 120), (90, 140, 90)) for _ in range(4)]
    return SimpleNamespace(send_tips=True, from_guide=strict, strict=strict, gi=gi, oi=None, tip_fingers=[1, 2, 3, 4],
                           tips=tips, tips_all=tips, geo_all=[], cw=1024, ch=1280, tip_idx={}, hidden=[], worn=None,
                           worn_sent=None, crop_idx={1: 4, 2: 5, 3: 6, 4: 7}, orig_grey=False, pointed=False,
                           images=[("scene.png", b"", "image/png")] * 8,
                           bn={"scene_ornament_original": True, "scene_tip_length": False})


def test_no_original_tip_photos_even_with_3d_ornaments():
    sp = sp_for()
    assert SceneMixin._add_tip_images(sp, WITH_3D) == "" and sp.tip_idx == {} and len(sp.images) == 8


def test_no_original_set_photo_for_ornaments():
    sp = sp_for()
    assert SceneMixin._add_ornament_original(sp, Image.new("RGB", (300, 100)), WITH_3D) is None
    assert len(sp.images) == 8


def test_old_mode_still_sends_every_tip_as_design_source():
    sp = sp_for(strict=False)
    text = SceneMixin._add_tip_images(sp, {})
    assert list(sp.tip_idx) == [1, 2, 3, 4] and "DESIGN DETAIL SOURCE" in text


def test_tip_names_point_to_worn_close_ups():
    names = SceneMixin._tip_names(sp_for())
    assert names[4] == "the ring finger's nail design in image 7" and names[1] == "the thumb's nail design in image 4"


def test_no_text_read_from_the_original_tips():
    sp = sp_for()
    me = SimpleNamespace(a=SimpleNamespace(settings={"banner": {"natural_level": 0}, "look": {}}))
    out = SceneMixin._bg_natural(me, sp, "", WITH_3D)
    assert GUIDE_ONLY_EN.format(g=3) in out
    for word in ("ribbon bows 12-92%", "DESIGN ZONES", "CHARACTER DIRECTION", "3D EXCEPTION", "tip image"):
        assert word not in out, word


def test_shape_comes_from_worn_example():
    sp = sp_for()
    me = SimpleNamespace(_tip_names=lambda s: SceneMixin._tip_names(s))
    out = SceneMixin._bg_tail_prompt(me, sp, WITH_3D)
    assert GUIDE_SHAPE_EN in out and "SQUOVAL" not in out


def test_prompt_says_worn_example_is_the_design_source():
    t = scene_ref_text(3, None, "left", 0, tip_detail=False)
    assert "Image 3 is the only design source: read each finger's design from THAT SAME finger in image 3" in t
    assert "re-drawn preview" not in t
    _, miss = scene_fingers_text([2, 3, 4, 5], None, 3, None, from_guide=True)
    assert "ring finger = its own nail in image 3" in miss and "= tip 4" not in miss
    _, old = scene_fingers_text([2, 3, 4, 5], {}, 3, None)
    assert "ring finger = tip 4" in old


# ---- 블랙체리 와인빛 글리터 네일-1: 약지(프렌치) 디자인이 중지에 갔어요 ----
# 원인: JSON 짝(가이드 글자 · 손가락별 조각)은 맞았어요. 그런데 ① 동그란 사진 전체도 같이 보냈고
#       ② 중지 조각 가장자리에 약지 프렌치 손톱이 같이 찍혀 있어서, 모델이 프렌치를 중지에 그렸어요.
# 수정: 동그란 사진 전체는 안 보내고 손가락별 조각만, 조각마다 가이드 그림과 같은 글자(I·M·R·L) + 다른 손톱은 회색.


def test_closeup_text_pairs_by_letter():
    names, miss = closeup_fingers_text([2, 3, 4, 5], {2: 3, 3: 4, 4: 5, 5: 6})
    assert names == "index finger, middle finger, ring finger, little finger"
    assert "thumb - no design" in miss and "ring finger = image 5 (marked R)" in miss


def test_finger_map_without_worn_photo_uses_letters():
    geo = {k: {"tip": (0.3, 0.2 * k), "base": (0.6, 0.2 * k), "w": 0.05} for k in (2, 3, 4, 5)}
    t = finger_map_text([geo], None, [2, 3, 4, 5], None, {2: 3, 3: 4, 4: 5, 5: 6}, guide_n=2)
    assert "image 5 is a close-up of exactly this finger's worn nail, marked 'R'" in t
    assert "SAME letter in the nail guide" in t and "image None" not in t


def test_closeup_gets_letter_mark():
    c = mark_closeup(Image.new("RGB", (384, 384), (240, 240, 240)), 4)
    assert c.size == (384, 384) and c.getpixel((5, 5)) == (240, 240, 240)
    assert any(c.getpixel((x, y))[0] > 200 and c.getpixel((x, y))[1] < 60 for x in range(10, 80) for y in range(5, 60))


def test_each_closeup_greys_other_nails():
    worn = Image.new("RGB", (400, 400), (230, 200, 180))
    geo = {}
    for k, x, col in ((3, 0.4, (90, 10, 20)), (4, 0.6, (250, 220, 220))):
        from PIL import ImageDraw
        ImageDraw.Draw(worn).rectangle((x * 400 - 20, 100, x * 400 + 20, 220), fill=col)
        geo[k] = {"tip": (x, 0.25), "base": (x, 0.55), "w": 0.1}
    sp = SimpleNamespace(strict=True, tip_fingers=[3, 4])
    crops = dict(SceneMixin._worn_crops(sp, worn, geo))
    px = list(crops[3].convert("RGB").tobytes())
    px = list(zip(px[0::3], px[1::3], px[2::3]))
    left = sum(abs(r - 250) < 8 and abs(g - 220) < 8 for r, g, b in px)
    assert left < 0.01 * len(px), "중지 조각에 약지 손톱이 (가장자리 몇 점 말고는) 없어야"
    assert any(r < 110 and g < 30 for r, g, b in px), "중지 자기 손톱은 그대로"


# ---- 모카빛 마블 네일과 라테 (2026-12-09 14:53): 엄지가 보이는 장면에서 디자인이 한 칸씩 밀렸어요 ----
# 동그란 사진: 엄지 데이지 · 검지 노랑 · 중지 진주꽃 · 약지 글리터 · 새끼 세이지 (맞음)
# 장면: 엄지 노랑 · 검지 진주꽃 · 중지 글리터 · 약지 세이지 · 새끼 세이지 (엄지 데이지 빠짐, 세이지 두 번)
# 원인: 확대 사진 소개 글이 'I index, M middle, R ring, L little' 만 적혀 있어 T(엄지) 조각이 설명에 없었어요.
#       이 장면은 엄지가 맨 위(컵 위로 접힘)라, 모델이 위에서부터 I · M · R · L 순서로 짝 맞추다 한 칸씩 밀렸어요.
#       엄지가 안 보이는 장면(푸른 네일과 레몬 칵테일 등)은 T 조각이 없어서 문제가 없었어요.


def test_closeup_intro_lists_thumb_when_thumb_is_sent():
    t = closeups_ref_text("right", {1: 3, 2: 4, 3: 5, 4: 6, 5: 7})
    assert "T thumb, I index, M middle, R ring, L little" in t
    assert "exactly 5 close-ups for exactly 5 labeled nails" in t
    assert "marked T goes onto the nail labeled T" in t, "엄지가 맨 위 · 맨 아래여도 건너뛰지 않게"


def test_closeup_intro_without_thumb_lists_only_sent_letters():
    t = closeups_ref_text("right", {2: 3, 3: 4, 4: 5, 5: 6})
    assert "I index, M middle, R ring, L little" in t and "T thumb" not in t
    assert "exactly 4 close-ups" in t and "marked T" not in t
