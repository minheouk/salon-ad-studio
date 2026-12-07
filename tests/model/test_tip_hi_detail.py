"""팁을 원본 해상도에서 다시 자르기(hi_detail) + 인식에 보내는 크기 설정 테스트 (OpenAI 호출 없음)."""

import os
import random
import sys

import numpy as np
import pytest
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src", "pipelines", "model"))

from nailshot import tip_crop  # noqa: E402
from nailshot.banner import set_hints  # noqa: E402
from nailshot.config import DEFAULTS, _check_rest  # noqa: E402
from nailshot.sheet import set_crop  # noqa: E402


def detailed_sheet(W=3600, H=2700):
    """큰 사진 위 팁 5개 세트: 팁마다 가는 줄무늬 + 작은 흰 점 (줄이면 뭉개지는 디테일)"""
    rnd = random.Random(1)
    img = Image.new("RGB", (W, H), (236, 232, 226))
    d = ImageDraw.Draw(img)
    tips = []
    for k in range(5):
        cx, cy = 0.2 + k * 0.14, 0.4
        x, y, w, h = cx * W, cy * H, 0.055 * W, 0.19 * H
        d.ellipse((x - w / 2, y - h / 2, x + w / 2, y + h / 2), fill=(210, 130, 150))
        for j in range(-40, 41, 6):
            d.line((x - w / 2, y + j * h / 90, x + w / 2, y + j * h / 90 + 8), fill=(120, 40, 70), width=2)
        for _ in range(25):
            px, py = x + rnd.uniform(-w / 3, w / 3), y + rnd.uniform(-h / 3, h / 3)
            d.ellipse((px - 4, py - 4, px + 4, py + 4), fill=(255, 255, 255))
        tips.append({"x": cx, "y": cy, "ex": cx, "ey": cy - 0.095, "bx": cx, "by": cy + 0.095, "w": 0.055 * W / H})
    return img, {"tips": tips, "tip_length": 0.19, "complete": True, "shape": "round", "length": "long"}


def sharpness(t):
    a = np.asarray(t.convert("L"), dtype=float)
    return float(np.abs(np.diff(a, axis=1)).mean() + np.abs(np.diff(a, axis=0)).mean())


def crop_tips(img, st, hi_size, monkeypatch, on):
    """배너 흐름 그대로: 1536 사진에서 세트 자르기 -> 1024 로 줄이기 -> (원본 hi_size) -> 팁 자르기"""
    monkeypatch.setattr(tip_crop, "TIP_HI_DETAIL", on)
    full, hi = img.copy(), img.copy()
    full.thumbnail((1536, 1536))
    hi.thumbnail((hi_size, hi_size))
    crop = set_crop(full, st)
    cr = crop.copy()
    cr.thumbnail((1024, 1024))
    return tip_crop.tip_crops(cr, set_hints(crop, cr, st, hi, False))


def test_tips_from_original_are_sharper(monkeypatch):
    img, st = detailed_sheet()
    before = crop_tips(img, st, 2560, monkeypatch, on=False)
    after = crop_tips(img, st, 2560, monkeypatch, on=True)
    assert len(before) == len(after) == 5
    for b, a in zip(before, after):     # data/ 의 nail_ref 표본이 없는 PC 는 원본 해상도 차이로 1~2px 반올림이 달라요
        assert abs(a.width - b.width) <= 0.02 * b.width and a.height == b.height, "팁 사진 크기 · 모양 맞추기는 그대로"
    for b, a in zip(before, after):
        assert sharpness(a) > sharpness(b) * 1.2, "원본에서 자른 팁이 더 선명해야 해요"


def test_small_original_keeps_old_tips(monkeypatch):
    img, st = detailed_sheet(1200, 900)          # 원본이 세트 사진보다 크지 않으면 다시 자르지 않아요
    before = crop_tips(img, st, 2560, monkeypatch, on=False)
    after = crop_tips(img, st, 2560, monkeypatch, on=True)
    assert [sharpness(t) for t in before] == pytest.approx([sharpness(t) for t in after])


@pytest.mark.parametrize("given, check, chart", [({}, 768, 480), ({"tip_check_size": 9999, "tip_chart_height": 10}, 1024, 200),
                                                 ({"tip_check_size": "x", "tip_chart_height": None}, 768, 480)])
def test_tip_size_settings_are_clamped(given, check, chart):
    s = {k: dict(v) for k, v in DEFAULTS.items()}
    for k in ("tip_check_size", "tip_chart_height"):
        s["design_analysis"].pop(k, None)
    s["design_analysis"].update(given)
    _check_rest(s)
    assert (s["design_analysis"]["tip_check_size"], s["design_analysis"]["tip_chart_height"]) == (check, chart)
