"""세트 사진에 위 · 아래 줄(옆 세트) 팁이 끼지 않는지 테스트 (OpenAI 호출 없음).
실험 20261207_162221: 줄 간격이 좁아 세트 사진에 옆 줄 팁 끝이 남았고, luna 세트 확인이 그 팁까지 이 줄로 봤어요."""

import os
import sys

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src", "pipelines", "model"))

from nailshot.sheet import neighbor_rows, set_crop  # noqa: E402

XS = [0.3, 0.38, 0.46, 0.54, 0.62]
ROWS = [(0.35, (60, 130, 70)), (0.52, (120, 20, 30)), (0.69, (230, 120, 130))]   # 줄 가운데 y, 색 (줄 간격 = 팁 길이 x 1.13)
L = 0.15


def sheet():
    img = Image.new("RGB", (1000, 1000), (235, 235, 235))
    d = ImageDraw.Draw(img)
    for y, c in ROWS:
        for x in XS:
            d.ellipse((x * 1000 - 32, (y - L / 2) * 1000, x * 1000 + 32, (y + L / 2) * 1000), fill=c)
    return img


def sets():
    return [{"tip_length": L, "tips": [{"x": x, "y": y, "ex": x, "ey": y - L / 2, "bx": x, "by": y + L / 2} for x in XS]}
            for y, _ in ROWS]


def colored(a, c, tol=40):
    return int((np.abs(a.astype(int) - np.array(c)).sum(axis=2) < tol).sum())


def test_middle_row_keeps_own_tips_and_drops_neighbors():
    img, ss = sheet(), sets()
    old = np.asarray(set_crop(img, ss[1]))
    new = np.asarray(set_crop(img, ss[1], neighbor_rows(ss, ss[1])))
    assert colored(old, ROWS[0][1]) + colored(old, ROWS[2][1]) > 200, "예전: 위 · 아래 줄 팁이 남았어요"
    assert colored(new, ROWS[0][1]) + colored(new, ROWS[2][1]) < 30, "지금: 옆 줄 팁은 하얗게"
    full = colored(np.asarray(img.crop((0, int(0.44 * 1000), 1000, int(0.60 * 1000)))), ROWS[1][1])
    assert colored(new, ROWS[1][1]) >= 0.97 * full, "이 줄 팁 5개는 끝까지 그대로"


def test_without_neighbors_is_unchanged():
    img, ss = sheet(), sets()
    a, b = np.asarray(set_crop(img, ss[0])), np.asarray(set_crop(img, ss[0], []))
    assert a.shape == b.shape and (a == b).all()


def test_neighbor_rows_skips_itself():
    ss = sets()
    rows = neighbor_rows(ss, ss[1])
    assert len(rows) == 2 and rows[0][0] == (0.3, 0.35) and rows[1][0] == (0.3, 0.69)
