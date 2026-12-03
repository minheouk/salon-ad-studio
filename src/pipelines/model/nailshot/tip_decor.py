"""손톱 밖으로 튀어나온 장식(캐릭터 귀 · 리본 고리 · 큰 참 등) 찾기.
팁을 자른 뒤 세트 사진에서 손가락마다 '손톱 본체 폭'보다 옆으로 더 나간 장식이 있는지 재요
-> 있는 손가락만 장식 끝까지 넓게 다시 자르고, 표본(nail_ref) 틀에서도 장식은 지우지 않아요."""

DECOR_SPILL = True          # 튀어나온 장식이 있는 팁만 장식까지 넓게 다시 잘라요 (False = 예전처럼 손톱 윤곽대로)

DECOR_KINDS = ("character", "charm3d", "other")   # luna 세트 확인에서 이런 장식이 있다고 한 팁만 재요
                            #   (무늬 · 색 · 무늬 없음만 있는 팁은 옆 팁 리본이 닿아도 장식으로 세지 않게)

DECOR_MIN_OVER = 1.4        # 손톱 본체 반폭의 이 배 넘게 옆으로 나간 줄 = 튀어나온 장식
                            #   (재는 범위는 옆 팁과의 중간선까지 - 촘촘한 세트의 중간선은 보통 본체의 1.1~1.3배라
                            #    옆 팁 장식이 넘어와도 여기 안 걸려요)

DECOR_MIN_ROWS = 0.05       # 그런 줄이 팁 길이의 이 비율 이상 이어져야 장식으로 봐요 (작은 들쭉날쭉 · 잡티 제외)

DECOR_MAX_ROWS = 0.7        # 한쪽 면에서 장식이 나온 줄이 팁 길이의 이 비율을 넘으면 장식이 아니라 판 · 배경 · 판 테두리가
                            #   이어 잡힌 거예요 (진짜 장식은 길이의 일부에만 있어요) -> 그 면은 안 써요

DECOR_MAX_RATIO = 2.6       # 손톱 본체 반폭의 이 배를 넘게 나갔으면 판 · 배경이 새어 잡힌 거예요 -> 그 면은 안 써요

DECOR_TERR_MARGIN = 0.15    # 장식 덩어리를 따는 구역: 옆 팁 축보다 팁 길이의 이만큼 더 멀어도 내 팁 쪽 (귀가 옆 팁 쪽으로 뻗어도)

DECOR_PAD = 1.08            # 다시 자를 때 장식 끝에서 더 남기는 여유 (배)

DECOR_BG_DIFF = 24          # 배경색과 RGB 차이 합이 이만큼 넘으면 팁 · 장식 색 (반투명한 흰 장식 · 연핑크 팁도 잡게 낮게)


def decor_fg(a, bg, close=5):
    """a: H x W x 3 (int16) · bg: 배경 RGB -> 팁 · 장식 색인 곳 (bool). 그림자(배경보다 어둡고 색은 거의 같음)는 빼요.
    close = 틈 메우기 크기 (px, 팁 크기에 맞춰요)"""
    import cv2
    import numpy as np
    bgv = np.array(bg, np.int16)
    diff = np.abs(a - bgv).sum(axis=2) > DECOR_BG_DIFF
    lum = a.mean(axis=2)
    blum = float(bgv.mean())
    tint = np.abs((a - lum[..., None]) - (bgv - blum)).sum(axis=2)
    shadow = (lum < blum - 6) & (tint < 18)
    gray = cv2.cvtColor(np.clip(a, 0, 255).astype(np.uint8), cv2.COLOR_RGB2GRAY)
    edges = cv2.Canny(gray, 15, 45) > 0               # 반투명한 장식은 윤곽 · 광택으로만 보여요
    m = ((diff & ~shadow) | edges).astype(np.uint8)
    k = max(5, int(close)) | 1
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)     # 속 채우기 (투명한 장식은 윤곽만 잡혀요)
    cv2.drawContours(m, cs, -1, 1, thickness=cv2.FILLED)
    return m > 0


def _center_label(lab, cx, cy, r):
    """(cx, cy) 의 덩어리 번호 - 가운데가 비었으면 반지름 r 안에서 가장 많은 덩어리"""
    import numpy as np
    h, w = lab.shape
    x, y = min(max(int(round(cx)), 0), w - 1), min(max(int(round(cy)), 0), h - 1)
    if lab[y, x]:
        return int(lab[y, x])
    r = max(2, int(r))
    win = lab[max(0, y - r):y + r + 1, max(0, x - r):x + r + 1]
    vals = win[win > 0]
    return int(np.bincount(vals).argmax()) if vals.size else 0


def _row_extents(xs, ys, cx, cy, ux, uy, length):
    """덩어리 픽셀 -> 손톱 길이 축의 줄마다 (줄 위치, 오른쪽 끝, 왼쪽 끝) - 축에서 잰 거리 (px)"""
    import numpy as np
    al = (xs - cx) * ux + (ys - cy) * uy
    ac = (xs - cx) * -uy + (ys - cy) * ux
    sel = np.abs(al) <= 0.45 * length               # 손톱 끝 · 뿌리 둥근 부분은 빼요
    rows, inv = np.unique(np.round(al[sel]).astype(int), return_inverse=True)
    right = np.full(len(rows), -np.inf)
    left = np.full(len(rows), -np.inf)
    np.maximum.at(right, inv, ac[sel])
    np.maximum.at(left, inv, -ac[sel])
    return rows, right, left


def _axis_coords(h, w, ax):
    """ax = (cx, cy, ux, uy, ...) -> 조각의 픽셀마다 (길이 축 위치, 옆 거리) 배열"""
    import numpy as np
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    cx, cy, ux, uy = ax[:4]
    return (xx - cx) * ux + (yy - cy) * uy, (xx - cx) * -uy + (yy - cy) * ux


def _over_sides(right, left, bR, bL, body, need):
    """줄마다 옆 끝 -> (본체보다 많이 나간 줄이 need 줄 이상인 면 목록, 축에서 장식 끝까지 거리)"""
    import numpy as np
    sides, reach = [], body
    for nm, ext, b in (("오른쪽", right, bR), ("왼쪽", left, bL)):
        over = ext > DECOR_MIN_OVER * b + 2
        if over.sum() < need or over.mean() > DECOR_MAX_ROWS:     # 너무 짧으면 잡티, 거의 전체 길이면 판 · 배경
            continue
        r = float(np.percentile(ext[over], 95))
        if r <= DECOR_MAX_RATIO * b:
            sides.append(nm)
            reach = max(reach, r)
    return sides, reach


def decor_spill(a, inside, bg, cx, cy, ux, uy, length, body_hint=None, near=None):
    """세트 사진 조각 a(H x W x 3) 에서 (cx, cy) 의 팁(손톱 길이 방향 ux, uy · 길이 length)이
    손톱 본체 폭 밖으로 튀어나온 장식을 가졌는지 -> {"reach", "body", "ratio", "sides", "comp"} 또는 None.
    reach = 축에서 장식 끝까지 거리, body = 손톱 본체 반폭 (px), comp = 팁 + 장식 덩어리 (bool, a 와 같은 크기).
    body_hint = luna 가 잰 손톱 반폭 (있으면 이걸 본체 폭으로 - 배경과 색이 비슷한 연한 팁은 사진으로 재면 작게 나와요)
    near = 옆 팁과의 중간선 안쪽 (bool) - 얼마나 튀어나왔는지는 여기까지만 재요 (옆 팁 장식이 넘어온 걸 내 장식으로 세지 않게)"""
    import cv2
    import numpy as np
    fg = decor_fg(a, bg, 0.035 * length) & inside
    _, lab = cv2.connectedComponents(fg.astype(np.uint8))
    c = _center_label(lab, cx, cy, 0.1 * length)
    if not c:
        return None
    comp = lab == c
    ys, xs = np.nonzero(comp if near is None else comp & near)
    rows, right, left = _row_extents(xs, ys, cx, cy, ux, uy, length)
    core = np.abs(rows) <= 0.35 * length
    if core.sum() < 6:
        return None
    # 손톱 본체 반폭 = 가운데 줄들 폭의 40% 값 (장식이 있는 줄이 절반 가까이 돼도 본체 폭으로)
    bR, bL = float(np.percentile(right[core], 40)), float(np.percentile(left[core], 40))
    if body_hint:
        bR = bL = float(body_hint)
    body = (bR + bL) / 2
    if body < 3:
        return None
    sides, reach = _over_sides(right, left, bR, bL, body, max(3, DECOR_MIN_ROWS * length))
    if not sides:
        return None
    if near is not None:          # 흐리지 않고 남길 곳은 옆 팁과의 중간선 안쪽만 (옆 팁 리본 조각이 딸려 오지 않게)
        comp = comp & near
    return {"reach": reach, "body": body, "ratio": reach / body, "sides": sides, "comp": comp}


def decor_in_tip(raw, body, bg, box):
    """잘라 세운 팁 사진(raw) 안의 장식 덩어리 (uint8 0/255): 팁 · 장식 색 중 손톱 본체(body 마스크)에 이어진 것.
    box(bool) = 볼 범위. 표본 틀로 옮길 때 이 부분은 지우지 않아요."""
    import cv2
    import numpy as np
    a = np.asarray(raw.convert("RGB")).astype(np.int16)
    inb = body > 0
    fg = (decor_fg(a, bg, 0.03 * a.shape[1]) & box) | inb
    _, lab = cv2.connectedComponents(fg.astype(np.uint8))
    near = cv2.dilate(inb.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    keep = np.unique(lab[near & fg])
    keep = keep[keep > 0]
    out_ = (np.isin(lab, keep) & ~inb).astype(np.uint8)
    ys = np.nonzero(inb.any(axis=1))[0]
    bh = (ys[-1] - ys[0] + 1) if ys.size else a.shape[0]
    n0, lab0, st0, _ = cv2.connectedComponentsWithStats(out_)
    for i in range(1, n0):        # 손톱 길이 거의 전체로 이어진 조각 = 판 · 배경 · 판 테두리 (장식 아님)
        if st0[i, cv2.CC_STAT_HEIGHT] > DECOR_MAX_ROWS * bh:
            out_[lab0 == i] = 0
    out = inb.astype(np.uint8) * 255
    # 반투명한 흰 장식(귀 등)은 윤곽만 잡혀요 -> 손톱 본체와 같이 틈을 크게 메우고 속을 채워요 (배경까지 덮지 않게 외곽선 안쪽만)
    k = max(5, int(0.07 * a.shape[1])) | 1
    big = cv2.morphologyEx(np.maximum(out_, inb.astype(np.uint8)), cv2.MORPH_CLOSE,
                           cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    cs, _ = cv2.findContours(big, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    cv2.drawContours(out, cs, -1, 255, thickness=cv2.FILLED)
    return np.where(box, out, inb * 255).astype(np.uint8)
