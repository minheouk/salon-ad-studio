"""입체 장식(비즈 · 큐빅 · 진주 · 참 · 캐릭터) 프롬프트 + 엄지 장식 장면 고르기 테스트 (OpenAI 호출 없음)."""

import itertools
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src", "pipelines", "model"))

from nailshot.banner import BannerJob  # noqa: E402
from nailshot.luna import LunaMixin  # noqa: E402
from nailshot.prompt_text import (  # noqa: E402
    FINGERS,
    ornament_3d_text,
    ornament_areas_text,
    ornament_items,
    ornament_source_text,
    raised_fingers,
    scene_fingers_text,
    solid_words,
)

# 43.png 세트 1 인식 결과에서 필요한 부분 (엄지 캐릭터 · 검지 리본 · 약지 큐빅 · 새끼 큐빅 하트)
ANALYSIS = {
    "tip_ornaments": [
        {"tip": 1, "detail": "Large translucent milky-white sculpted bow", "raised": True},
        {"tip": 2, "detail": "Translucent white sculpted bow", "raised": True},
        {"tip": 4, "detail": "Cluster of silver rhinestones", "raised": True},
        {"tip": 5, "detail": "Small silver rhinestone heart", "raised": True},
        {"tip": 3, "detail": "painted dots", "raised": False},
    ],
    "tips_en": ["Sheer milky blush-pink base. A large translucent white bow crosses the center",
                "Sheer milky-pink base with a translucent white spotted ribbon", "Sheer pink base, leopard spots",
                "Pale-pink base with a rhinestone cluster", "Blush-pink base with a rhinestone heart"],
}


def test_only_raised_ornament_fingers_get_3d_text():
    assert raised_fingers(ANALYSIS, [2, 3, 4, 5]) == [2, 4, 5], "평면 장식(중지)은 빼요"
    t = ornament_3d_text(ANALYSIS, [2, 3, 4, 5])
    assert "SOLID 3D ORNAMENTS" in t and "3D EXCEPTION TO EXACT COPY" in t
    assert "index finger, ring finger and little finger nails" in t
    assert "middle" not in t
    assert "SOLID" not in ornament_3d_text(ANALYSIS, [2], solid=False), "동그란 사진은 SOLID 문장이 이미 있어요"


def test_no_raised_ornament_no_text():
    plain = {"tip_ornaments": [{"tip": 3, "detail": "dots", "raised": False}]}
    assert ornament_3d_text(plain, [1, 2, 3, 4, 5]) == ""
    assert ornament_source_text(plain, [1, 2, 3, 4, 5], "image 4") == ""
    assert ornament_3d_text({}, [1, 2, 3]) == ""


def test_ornament_source_only_for_ornaments():
    t = ornament_source_text(ANALYSIS, [2, 3, 4, 5], "image 4", " (image 3) and its close-ups")
    assert t.startswith(" 3D ORNAMENT SOURCE: image 4 is the original tip-set photo")
    assert "raised ornaments ONLY" in t and "Everything else on every nail" in t
    assert "worn example (image 3) and its close-ups only to see where the nail sits" in t
    assert ornament_source_text(ANALYSIS, [2, 3, 4, 5], None) == "", "원본을 못 보내면 문장도 없어요"


def test_solid_words_changes_only_ornament_phrases():
    assert solid_words("a large translucent white bow") == "a large thick clear 3D resin white bow"
    assert solid_words("a see-through heart charm") == "a thick clear 3D resin heart charm"
    assert solid_words("sheer pink base, translucent nude area") == "sheer pink base, translucent nude area"
    _, text = scene_fingers_text([1, 2, 3, 4, 5], ANALYSIS)
    assert "translucent white" not in text


COMBOS = [c for n in range(1, 6) for c in itertools.combinations(range(1, 6), n)]


@pytest.mark.parametrize("orn", COMBOS)
def test_any_finger_combination(orn):
    """엄지 ~ 새끼 어느 손가락 조합에 입체 장식이 있어도 그 손가락만, 그 부분만 잡아요 (31가지 모두)"""
    an = {"tip_ornaments": [{"tip": k, "detail": "rhinestone", "raised": True, "start_pct": 20 + k, "end_pct": 50 + k,
                             "side": "center"} for k in orn]}
    assert raised_fingers(an, range(1, 6)) == list(orn)
    areas = ornament_areas_text(an, range(1, 6))
    for k in range(1, 6):
        assert (f"{FINGERS[k - 1]} nail: {20 + k}-{50 + k}%" in areas) == (k in orn)
    shown = [2, 3, 4, 5]                               # 엄지가 안 보이는 장면: 보이는 손가락 중 장식 있는 것만
    assert raised_fingers(an, shown) == [k for k in orn if k in shown]
    assert (ornament_3d_text(an, shown) == "") == (not any(k in shown for k in orn))


def test_set_check_zone_adds_missed_ornament():
    """디자인 인식이 놓친 장식도 세트 확인의 입체 구간으로 잡아요 (같은 장식은 한 번만)"""
    an = {"tip_ornaments": [{"tip": 2, "detail": "bow", "raised": True, "start_pct": 40, "end_pct": 60}],
          "tip_3d_zones": [[{"fe": 5, "fe_end": 30, "side": "left", "kind": "charm3d"}],   # 엄지: 놓친 장식
                           [{"fe": 42, "fe_end": 62, "side": "center", "kind": "charm3d"}],  # 검지: 같은 장식
                           [], [], [{"fe": 70, "fe_end": 90, "side": "center", "kind": "character"}]]}
    items = ornament_items(an, range(1, 6))
    assert sorted(items) == [1, 2, 5]
    assert len(items[2]) == 1, "겹치는 구간은 같은 장식"
    assert items[5][0]["detail"].startswith("3D character")
    areas = ornament_areas_text(an, range(1, 6))
    assert "thumb nail: 5-30%, left side" in areas and "little finger nail: 70-90%" in areas
    assert "middle" not in areas


def test_areas_text_says_rest_stays_flat():
    an = {"tip_ornaments": [{"tip": 3, "detail": "pearl", "raised": True, "start_pct": 10, "end_pct": 25},
                            {"tip": 3, "detail": "painted line", "raised": False, "start_pct": 30, "end_pct": 90}]}
    t = ornament_3d_text(an, range(1, 6))
    assert "middle finger nail: 10-25%" in t and "30-90" not in t, "평면 무늬 구간은 입체 목록에 안 들어가요"
    assert "Only these areas hold raised ornaments" in t and "stay flat polish" in t


class Model:
    def __init__(self, thumbs):
        self.thumbs = thumbs

    def _thumb_shown(self, scene_id):
        return scene_id in self.thumbs


def job(thumbs):
    j = BannerJob.__new__(BannerJob)
    j.model = Model(thumbs)
    j.hands_all = [{"id": "spark/a.png", "category": "스파클링"}, {"id": "spark/b.png", "category": "스파클링"},
                   {"id": "mug/c.png", "category": "머그컵"}]
    return j


def test_thumb_ornament_switches_to_thumb_scene_in_same_mood():
    j = job({"spark/b.png", "mug/c.png"})
    assert j.thumb_scene(j.hands_all[0], ANALYSIS)["id"] == "spark/b.png"


def test_thumb_scene_keeps_mood_and_plain_thumbs():
    j = job({"mug/c.png"})                       # 같은 분위기에 엄지 보이는 장면이 없으면 그대로 (분위기는 안 바꿔요)
    assert j.thumb_scene(j.hands_all[0], ANALYSIS)["id"] == "spark/a.png"
    no_thumb_orn = {"tip_ornaments": [{"tip": 2, "detail": "bow", "raised": True}]}
    j = job({"spark/b.png"})
    assert j.thumb_scene(j.hands_all[0], no_thumb_orn)["id"] == "spark/a.png", "엄지 장식이 없으면 바꾸지 않아요"


class Luna(LunaMixin):
    scene_url = "data:image/jpeg;base64,AAAA"
    scene_hands = [{"id": "spark/a.png", "category": "스파클링", "keywords": "", "title": "A"},
                   {"id": "mug/c.png", "category": "머그컵", "keywords": "", "title": "C"}]

    def ref_hands(self, scene_id):
        return [{"nails": {1: (0, 0), 2: (0, 0)} if scene_id == "mug/c.png" else {2: (0, 0)}}]


def test_scene_choice_marks_thumb_visible_for_tip_sets():
    ins, _ = Luna()._scene_choice_part("", [], tipset=True)
    assert "2=[머그컵] C [thumb visible]" in ins and "1=[스파클링] A," in ins
    assert "THUMB ORNAMENT" in ins
    ins, _ = Luna()._scene_choice_part("", [], tipset=False)
    assert "[thumb visible]" not in ins.split("THUMB ORNAMENT")[0] and "THUMB ORNAMENT" not in ins
