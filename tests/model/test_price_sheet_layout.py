"""가격표 배지 줄/열 맞춤 + 중복 세트 제거 테스트 (OpenAI 호출 없음)."""

import os
import sys

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src", "pipelines", "model"))

from nailshot.price_sheet import EDGE, _badge_layout, _fit_badge, _fit_badges, _layout_split_x, price_sheet  # noqa: E402
from nailshot.sheet import drop_duplicate_sets  # noqa: E402

W, H = 1000, 1250


def make_set(x0, y, dy=0.0, dx_end=0.0, length=0.08, n=5, step=0.06):
    """팁 n개 세트. dy = 이 세트만 가진 y 오차, dx_end = 마지막 팁 x 오차 (luna 좌표가 세트마다 다르게 틀린 상황)."""
    tips = []
    for k in range(n):
        x = x0 + k * step + (dx_end if k == n - 1 else 0.0)
        cy = y + dy * (k % 2)               # 세트 안에서도 들쭉날쭉
        tips.append({"x": x, "y": cy, "ex": x, "ey": cy - length / 2 + dy, "bx": x, "by": cy + length / 2 + 2 * dy})
    return {"tips": tips, "tip_length": length, "complete": True}


def two_column_sheet():
    """2열 x 4줄, 세트마다 오차가 다른 좌표"""
    errs = [(0.0, 0.0), (0.012, -0.01), (-0.008, 0.015), (0.015, 0.0)]
    sets = []
    for r, (dy, dx) in enumerate(errs):
        y = 0.25 + r * 0.15
        sets.append(make_set(0.15, y, dy=dy, dx_end=dx))
        sets.append(make_set(0.57, y, dy=-dy, dx_end=-dx))
    return sets


def layout_of(sets):
    d = ImageDraw.Draw(Image.new("RGB", (W, H)))
    badge = _fit_badge(d, ["5.5", "7.1"], W, H)
    spots, pads = _badge_layout(sets, W, H, badge, _layout_split_x(sets))
    assert pads == (0, 0), "자리가 넉넉한 사진은 넓히지 않아요"
    return spots, badge


def test_badges_share_row_y_and_column_x():
    sets = two_column_sheet()
    spots, _ = layout_of(sets)
    for r in range(4):
        left, right = spots[id(sets[2 * r])], spots[id(sets[2 * r + 1])]
        assert left[1] == right[1], "같은 줄의 왼쪽 · 오른쪽 배지 높이가 같아야 해요"
    assert len({spots[id(st)][0] for st in sets[0::2]}) == 1, "왼쪽 열 배지는 세로 일직선"
    assert len({spots[id(st)][0] for st in sets[1::2]}) == 1, "오른쪽 열 배지는 세로 일직선"


def test_badges_stay_outside_tips_and_rows():
    sets = two_column_sheet()
    spots, badge = layout_of(sets)
    left_min = min(t["x"] for st in sets[0::2] for t in st["tips"]) * W
    right_max = max(t["x"] for st in sets[1::2] for t in st["tips"]) * W
    for st in sets[0::2]:
        assert spots[id(st)][0] + badge["w"] < left_min, "왼쪽 열 배지는 가장 왼쪽 팁보다 바깥"
    for st in sets[1::2]:
        assert spots[id(st)][0] > right_max, "오른쪽 열 배지는 가장 오른쪽 팁보다 바깥"
    ys = sorted({spots[id(st)][1] for st in sets})
    assert all(b - a > badge["h"] for a, b in zip(ys, ys[1:])), "줄마다 배지가 겹치지 않아요"


def test_duplicate_set_is_removed():
    sets = two_column_sheet()
    dup = make_set(0.15 + 0.004, 0.40 + 0.006)          # 2번째 줄 왼쪽 세트를 살짝 어긋나게 한 번 더
    out = drop_duplicate_sets(sets[:3] + [dup] + sets[3:], aspect=H / W)
    assert len(out) == len(sets)
    assert dup not in out


def test_neighbour_sets_are_not_duplicates():
    sets = two_column_sheet()
    assert drop_duplicate_sets(sets, aspect=H / W) == sets
    side_by_side = [make_set(0.1, 0.3), make_set(0.42, 0.3)]     # 같은 줄에 붙어 있는 다른 세트
    assert drop_duplicate_sets(side_by_side, aspect=H / W) == side_by_side


def test_price_sheet_draws_one_badge_per_cell():
    sets = two_column_sheet()
    dup = dict(sets[2])                                   # 같은 자리 · 같은 가격 (중복이 남았을 때)
    priced = [(st, "5.5" if i % 2 == 0 else "7.1") for i, st in enumerate(sets)] + [(dup, "5.5")]
    img = Image.new("RGB", (W, H), (240, 240, 240))
    out = price_sheet(img, priced, layout_sets=sets + [dup])
    assert out.size == (W, H)


def strip_sets(w, h):
    """이번 문제 사진: 한 줄 띠(523x91)에 세트 2개가 좌우로 붙어 있고 팁이 사진 양 끝까지 차 있음"""
    def one(x0, x1):
        xs = [x0 + (x1 - x0) * k / 4 for k in range(5)]
        return {"tips": [{"x": x / w, "y": 0.5, "ex": x / w, "ey": 0.1, "bx": x / w, "by": 0.9} for x in xs],
                "tip_length": 0.8}
    return one(25, 245), one(285, w - 25)


def test_two_sets_in_one_row_get_outer_badges():
    w, h = 523, 91
    s1, s2 = strip_sets(w, h)
    img = Image.new("RGB", (w, h), (250, 250, 250))
    badge = _fit_badge(ImageDraw.Draw(img), ["5.0", "7.5"], w, h)
    split_x = _layout_split_x([s1, s2])
    assert split_x is not None, "한 줄에 세트 2개면 2열 (왼쪽 세트는 왼쪽에)"
    _, (pad_l, pad_r) = _badge_layout([s1, s2], w, h, badge, split_x)
    assert pad_l > 0 and pad_r > 0, "팁이 끝까지 차 있으면 원래 크기로는 자리가 없어요"
    canvas, spots = _fit_badges(img, [s1, s2], badge, split_x)
    assert canvas.size == (w, h), "가격표 크기는 그대로"
    f = 1 - (pad_l + pad_r) / w                     # 대략 이만큼 줄었어요
    assert 0.6 <= f < 1
    (x1, y1, *_), (x2, y2, *_) = spots[id(s1)], spots[id(s2)]
    assert EDGE <= x1 and x2 + badge["w"] <= w - EDGE, "배지는 캔버스 안"
    assert y1 == y2, "같은 줄이라 높이도 같아요"
    assert x1 + badge["w"] < x2, "왼쪽 · 오른쪽 배지가 각 세트 바깥으로 갈라져요"


def test_strip_tips_are_not_covered():
    """줄인 사진에서 팁 자리(진한 색)를 배지가 덮지 않아요"""
    w, h = 523, 91
    s1, s2 = strip_sets(w, h)
    img = Image.new("RGB", (w, h), (250, 250, 250))
    d = ImageDraw.Draw(img)
    for st in (s1, s2):
        for t in st["tips"]:
            x = t["x"] * w
            d.ellipse((x - 18, 10, x + 18, 81), fill=(200, 60, 90))
    out = price_sheet(img, [(s1, "5.0"), (s2, "7.5")], layout_sets=[s1, s2])
    assert out.size == (w, h)
    badge = _fit_badge(ImageDraw.Draw(img), ["5.0", "7.5"], w, h)
    canvas, spots = _fit_badges(img, [s1, s2], badge, _layout_split_x([s1, s2]))
    for x, y, *_ in spots.values():
        area = np.asarray(canvas.crop((x, y, x + badge["w"], y + badge["h"])))
        tip_px = ((area[..., 0] > 150) & (area[..., 1] < 120)).mean()
        assert tip_px < 0.02, "배지 자리에 팁이 없어야 해요"
