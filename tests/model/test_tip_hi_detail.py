"""인식에 보내는 팁 크기 설정값(tip_check_size · tip_chart_height) 범위 검사 테스트 (OpenAI 호출 없음)."""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src", "pipelines", "model"))

from nailshot.config import DEFAULTS, _check_rest


@pytest.mark.parametrize("given, check, chart", [({}, 768, 480), ({"tip_check_size": 9999, "tip_chart_height": 10}, 1024, 200),
                                                 ({"tip_check_size": "x", "tip_chart_height": None}, 768, 480)])
def test_tip_size_settings_are_clamped(given, check, chart):
    s = {k: dict(v) for k, v in DEFAULTS.items()}
    for k in ("tip_check_size", "tip_chart_height"):
        s["design_analysis"].pop(k, None)
    s["design_analysis"].update(given)
    _check_rest(s)
    assert (s["design_analysis"]["tip_check_size"], s["design_analysis"]["tip_chart_height"]) == (check, chart)
