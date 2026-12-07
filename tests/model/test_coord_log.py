"""세트 나누기 좌표 기록 테스트 (OpenAI 호출 없음): luna 원본 좌표 · 세트 사진 위 luna -> 보정 좌표가 실험 기록에 남는지."""

import json
import os
import sys

from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src", "pipelines", "model"))

from nailshot.coord_log import LUNA_KEY, ROW_KEY, luna_coords, row_coords  # noqa: E402
from nailshot.report import RunReport  # noqa: E402

ST = {"tip_length": 0.15, "tips": [{"x": 0.33456, "y": 0.36, "ex": 0.33, "ey": 0.29, "bx": 0.34, "by": 0.43, "w": 0.07},
                                   {"x": 0.41, "y": 0.36}]}


def test_luna_coords_keeps_every_tip_in_ratio():
    d = json.loads(luna_coords(ST, turn=2.34))
    assert d["회전 보정(도)"] == 2.3 and d["팁 길이"] == 0.15
    assert d["팁"][0] == [0.335, 0.36, 0.33, 0.29, 0.34, 0.43, 0.07]
    assert d["팁"][1] == [0.41, 0.36, None, None, None, None, None], "모르는 값은 null"


def test_row_coords_shows_luna_and_fixed():
    img = Image.new("RGB", (300, 120))
    before = {"pts": [(50, 60), (100, 60)], "ends": [(50, 20), (100, 20)], "bases": [(50, 100), (100, 100)]}
    after = dict(before, pts=[(52, 66), (102, 66)], ends=[(52, 30), (102, 30)])
    d = json.loads(row_coords(img, before, after))
    assert d["세트 사진 크기"] == [300, 120]
    assert d["luna"][0] == [50, 60, 50, 20, 50, 100] and d["보정"][0] == [52, 66, 52, 30, 50, 100]
    assert json.loads(row_coords(img, before, before))["보정"] == "같음"


def test_coords_land_in_report_rows():
    r = RunReport({})
    r.item(0, **{LUNA_KEY: luna_coords(ST), ROW_KEY: "{}"})
    items = next(v for v in r.rows() if isinstance(v, list) and v and isinstance(v[0], dict) and "세트" in v[0])
    assert LUNA_KEY in items[0] and ROW_KEY in items[0], "세트별 결과 칸으로 들어가요 (엑셀 · runs.jsonl)"
