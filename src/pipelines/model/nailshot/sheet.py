"""팁 모음 사진 다루기: 세트 줄 순서 · 사진 세우기(회전 보정) · 세트 하나씩 자르기 · 세트 위/아래 (가격표는 price_sheet.py)."""
import math

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

SET_ROTATE_MIN_DEG = 2.0  # 이보다 덜 기울었으면 돌리지 않아요


def set_axis_turn(ends, bases):
    """팁마다 손톱 끝 · 뿌리 점 -> 팁 축이 세로가 되게 돌릴 각도 (rotate_keep 의 deg, -90~90) 또는 None.
    축은 방향이 없어서(위/아래는 나중에 luna 가) 2배 각도로 평균해요."""
    s = c = 0.0
    n = 0
    for e, b in zip(ends or [], bases or []):
        if not e or not b:
            continue
        vx, vy = e[0] - b[0], e[1] - b[1]
        if math.hypot(vx, vy) < 1:
            continue
        a = math.atan2(-vx, vy)                       # 이 각도만큼 돌리면 (vx, vy) 의 가로 성분이 0
        s += math.sin(2 * a); c += math.cos(2 * a); n += 1
    if not n or math.hypot(s, c) < 0.3 * n:          # 팁 축이 제각각이면 돌리지 않아요
        return None
    return math.degrees(math.atan2(s, c) / 2)


SPLIT_MORE_ROUNDS = 2      # 세트 나누기: 처음 찾은 뒤 '찾은 세트를 하얗게 가린 사진'으로 남은 세트를 더 찾는 횟수 (0 = 끔)


def cover_found_sets(img, sets):
    """찾은 세트(팁 중심 줄)를 하얀 띠로 가린 사진 - 남은 세트를 다시 찾을 때만 써요 (팁 자르기에는 안 써요)."""
    out = img.convert("RGB").copy()
    W, H = out.size
    d = ImageDraw.Draw(out)
    cl = lambda v: max(0.0, min(1.0, float(v)))
    for st in sets:
        ts = [t for t in st.get("tips", []) if "x" in t and "y" in t]
        if not ts:
            continue
        L = max(0.03, min(0.5, float(st.get("tip_length") or 0.1))) * H
        r = int(0.62 * L)
        for t in ts:
            for k in (("x", "y"), ("ex", "ey"), ("bx", "by")):
                if k[0] in t and k[1] in t:
                    x, y = cl(t[k[0]]) * W, cl(t[k[1]]) * H
                    d.ellipse((x - r, y - r, x + r, y + r), fill=(255, 255, 255))
        pts = sorted(((cl(t["x"]) * W, cl(t["y"]) * H) for t in ts))
        if len(pts) > 1:
            d.line(pts, fill=(255, 255, 255), width=2 * r)
    return out


def new_sets_only(found, more):
    """다시 찾은 세트 중 이미 찾은 세트와 겹치지 않는 것만 (팁 중심이 기존 팁과 팁 길이 절반보다 가까우면 같은 세트)."""
    old = [(float(t["x"]), float(t["y"]), max(0.02, float(st.get("tip_length") or 0.1)))
           for st in found for t in st.get("tips", []) if "x" in t and "y" in t]
    keep = []
    for st in more or []:
        ts = [t for t in st.get("tips", []) if "x" in t and "y" in t]
        if len(ts) < 3:
            continue
        near = sum(1 for t in ts if any(math.hypot(float(t["x"]) - x, float(t["y"]) - y) < 0.5 * L for x, y, L in old))
        if near * 2 < len(ts):
            keep.append(st)
            old += [(float(t["x"]), float(t["y"]), max(0.02, float(st.get("tip_length") or 0.1))) for t in ts]
    return keep


def sets_reading_order(sets):
    """세트 인식 결과 -> 사진 읽는 순서 (위 줄부터, 같은 줄은 왼쪽부터). 가격 · 세트 번호를 이 순서로 매겨요."""
    def info(st):
        ts = [t for t in st.get("tips", []) if "x" in t and "y" in t]
        if not ts:
            return 9.0, 9.0, 0.1
        return (sum(float(t["y"]) for t in ts) / len(ts), sum(float(t["x"]) for t in ts) / len(ts),
                max(0.02, float(st.get("tip_length") or 0.1)))
    rows = []
    for st in sorted(sets, key=lambda s: info(s)[0]):
        cy, cx, L = info(st)
        if rows and abs(cy - rows[-1][0]) < 0.6 * L:
            rows[-1][1].append(st)
        else:
            rows.append([cy, [st]])
    return [st for _, r in rows for st in sorted(r, key=lambda s: info(s)[1])]


def _price_font(size):
    for f in ("C:/Windows/Fonts/malgunbd.ttf", "C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/arialbd.ttf",
              "C:/Windows/Fonts/malgun.ttf", "C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/arial.ttf",
              "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(f, size)
        except Exception:
            pass
    return ImageFont.load_default()


def set_crop(img, st):
    """세트 1개(팁 중심점들) -> 그 줄만 또렷하고 둘레는 부드럽게 하얗게 한 잘라낸 사진 (세트 인식 결과). 줄을 못 만들면 None."""
    W, H = img.size
    cl = lambda v: max(0.0, min(1.0, float(v)))
    tips = [t for t in st.get("tips", []) if "x" in t and "y" in t]
    pts = [(cl(t["x"]) * W, cl(t["y"]) * H) for t in tips]
    ends = [(cl(t["ex"]) * W, cl(t["ey"]) * H) if "ex" in t and "ey" in t else None for t in tips]
    bases = [(cl(t["bx"]) * W, cl(t["by"]) * H) if "bx" in t and "by" in t else None for t in tips]
    wids = [cl(t.get("w") or 0) * H for t in tips]                 # luna: 팁마다 폭 (세트 사진 픽셀, 0 = 모름)
    try:
        ref = int(st.get("reference") or 0) - 1                   # luna: 모양 기준 팁 (luna 목록 순서, 0부터)
    except (TypeError, ValueError):
        ref = -1
    refs = [k == ref for k in range(len(tips))]
    if len(pts) < 2:
        return None
    # 줄 방향(가장 먼 두 점)으로 정렬 -> 줄을 따라 이어진 순서 (손가락 순서는 똑바로 세운 뒤 tip_crops 에서)
    i0, i1 = max(((i, j) for i in range(len(pts)) for j in range(len(pts))),
                 key=lambda ij: (pts[ij[0]][0] - pts[ij[1]][0]) ** 2 + (pts[ij[0]][1] - pts[ij[1]][1]) ** 2)
    dx, dy = pts[i1][0] - pts[i0][0], pts[i1][1] - pts[i0][1]
    order = sorted(range(len(pts)), key=lambda k: pts[k][0] * dx + pts[k][1] * dy)
    pts, ends, bases = [pts[k] for k in order], [ends[k] for k in order], [bases[k] for k in order]
    wids, refs = [wids[k] for k in order], [refs[k] for k in order]
    L = max(0.03, min(0.5, float(st.get("tip_length") or 0.1))) * H
    (x0, y0), (x1, y1) = pts[0], pts[-1]
    n = math.hypot(x1 - x0, y1 - y0) or 1.0
    ux, uy = (x1 - x0) / n, (y1 - y0) / n
    ext = 0.3 * L
    line = [(x0 - ux * ext, y0 - uy * ext)] + pts + [(x1 + ux * ext, y1 + uy * ext)]
    m = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(m)
    r = int(0.72 * L)          # 팁 끝의 투명 부분까지 또렷하게 (0.62 -> 0.72)
    d.line(line, fill=255, width=2 * r, joint="curve")
    for x, y in (line[0], line[-1]):
        d.ellipse((x - r, y - r, x + r, y + r), fill=255)
    # luna 가 찾은 세트 줄만 또렷하게, 둘레는 부드럽게 하얗게 (다른 세트 · 판이 섞여 보이지 않게)
    m = m.filter(ImageFilter.GaussianBlur(max(2, L * 0.06)))
    faded = Image.blend(img, Image.new("RGB", (W, H), (245, 245, 245)), 0.82)
    out = Image.composite(img, faded, m)
    bx = m.point(lambda v: 255 if v > 20 else 0).getbbox()
    if not bx:
        return None
    pad = int(0.25 * L)
    bx = (max(0, bx[0] - pad), max(0, bx[1] - pad), min(W, bx[2] + pad), min(H, bx[3] + pad))
    if min(bx[2] - bx[0], bx[3] - bx[1]) < 48:
        return None
    out = out.crop(bx)
    pts = [(x - bx[0], y - bx[1]) for x, y in pts]
    ends = [(e[0] - bx[0], e[1] - bx[1]) if e else None for e in ends]
    bases = [(b[0] - bx[0], b[1] - bx[1]) if b else None for b in bases]
    # 세트는 돌리지 않아요: 팁 순서 = 사진에 보이는 왼쪽 -> 오른쪽 그대로. 방향은 tip_crops 에서 팁마다 세워요
    out.info["tip_pts"] = pts      # 팁을 하나씩 잘라 손가락별 참고 사진으로 써요
    out.info["tip_ends"] = ends    # 팁마다 손톱 끝(손가락이 뻗는 쪽) 점 - luna
    out.info["tip_bases"] = bases  # 팁마다 손톱 뿌리(큐티클 쪽) 점 - luna
    out.info["tip_len"] = L
    out.info["tip_wids"] = wids    # 팁마다 폭 - luna (크기 비율에 써요)
    out.info["tip_refs"] = refs    # 모양 기준 팁 표시 (True 하나) - luna
    return out


def hi_set(hi_src, st, cr):
    """고해상도 원본(회전 보정한 사진) + 세트 인식 결과 + 보통 크기 세트 사진 -> {"hi": 고해상도 세트 사진, "hi_scale": 배율}.
    같은 세트를 같은 비율로 잘라서 좌표는 배율만 곱하면 돼요. 원본이 더 크지 않거나 실패하면 {}."""
    if hi_src is None:
        return {}
    try:
        c = set_crop(hi_src, st)
    except Exception:
        return {}
    if c is None or c.width <= cr.width * 1.05:
        return {}
    return {"hi": c, "hi_scale": c.width / cr.width}


SHEET_ROW_AXIS_MAXDIFF = 35  # 줄 방향 각도와 팁 축 각도가 이보다 크게 다르면 (팁이 줄과 수직이 아닌 사진) 팁 축 값을 써요


def _row_turn(sets, W, H):
    """세트마다 팁 중심들을 이은 줄 -> 그 줄이 가로가 되게 돌릴 각도 (rotate_keep deg, -90~90) 또는 None.
    팁 3개 이상인 세트만, 팁 수로 가중 (2배 각도 평균). 줄들이 제각각이면 None."""
    cl = lambda v: max(0.0, min(1.0, float(v)))
    s_ = c_ = 0.0
    wsum = 0
    for st in sets or []:
        pts = [(cl(t["x"]) * W, cl(t["y"]) * H) for t in st.get("tips", []) if "x" in t and "y" in t]
        if len(pts) < 3:
            continue
        mx = sum(p[0] for p in pts) / len(pts); my = sum(p[1] for p in pts) / len(pts)
        sxx = sum((p[0] - mx) ** 2 for p in pts); syy = sum((p[1] - my) ** 2 for p in pts)
        sxy = sum((p[0] - mx) * (p[1] - my) for p in pts)
        th = 0.5 * math.atan2(2 * sxy, sxx - syy)          # 줄 방향 (주축)
        a = math.atan2(math.sin(th), math.cos(th))         # rotate_keep 으로 이만큼 돌리면 줄이 가로
        s_ += len(pts) * math.sin(2 * a); c_ += len(pts) * math.cos(2 * a); wsum += len(pts)
    if not wsum or math.hypot(s_, c_) < 0.5 * wsum:
        return None
    return math.degrees(math.atan2(s_, c_) / 2)


def robust_sheet_turn(sets, W, H, ends, bases):
    """회전 보정 각도: 줄 방향(안정) 먼저, 팁 축(luna 끝 · 뿌리 점)은 줄 방향을 못 재거나 크게 다를 때만."""
    axis = set_axis_turn(ends, bases)
    row = _row_turn(sets, W, H)
    if row is None:
        return axis
    if axis is not None and abs(((row - axis) + 90) % 180 - 90) > SHEET_ROW_AXIS_MAXDIFF:
        print(f"  [회전 보정] 줄 방향 {row:.1f}도 / 팁 축 {axis:.1f}도가 많이 달라서 팁 축을 써요")
        return axis
    print(f"  [회전 보정] 줄 방향 {row:.1f}도로 맞춰요 (luna 팁 축 평균 {axis if axis is None else round(axis, 1)}도는 참고)")
    return row


def _sheet_turn_deg(sets, W, H):
    """사진의 모든 팁(손톱 끝 · 뿌리 점) + 세트 줄 -> 돌릴 각도 또는 None"""
    cl = lambda v: max(0.0, min(1.0, float(v)))
    ends, bases = [], []
    for st in sets or []:
        for t in st.get("tips", []):
            if all(k in t for k in ("ex", "ey", "bx", "by")):
                ends.append((cl(t["ex"]) * W, cl(t["ey"]) * H))
                bases.append((cl(t["bx"]) * W, cl(t["by"]) * H))
    return robust_sheet_turn(sets, W, H, ends, bases)


def sheet_turn(img, sets):
    """사진 전체 + 세트 인식 결과 -> 사진의 모든 팁 축이 세로가 되게 돌릴 각도 (rotate_keep deg). 돌릴 필요 없으면 0."""
    turn = _sheet_turn_deg(sets, *img.size)
    return 0.0 if turn is None or abs(turn) < SET_ROTATE_MIN_DEG else turn


def straighten_sheet(img, sets):
    """사진 전체 + 세트 인식 결과 -> (Y축이 위아래로 똑바른 사진, 그 사진 기준 세트 목록, 돌린 각도).
    사진의 모든 팁 축으로 한 번만 돌려요 (세트마다 따로 X). 돌린 세트마다 "_orig" = 원래 결과 (가격표 등 원본 사진용)."""
    W, H = img.size
    turn = _sheet_turn_deg(sets, W, H)
    if turn is None or abs(turn) < SET_ROTATE_MIN_DEG:
        return img, [dict(st, _orig=st) for st in sets], 0.0
    out, mp = rotate_keep(img, turn)
    W2, H2 = out.size
    cl = lambda v: max(0.0, min(1.0, float(v)))

    def moved(t):
        t2 = dict(t)
        for kx, ky in (("x", "y"), ("ex", "ey"), ("bx", "by")):
            if kx in t and ky in t:
                x, y = mp((cl(t[kx]) * W, cl(t[ky]) * H))
                t2[kx], t2[ky] = x / W2, y / H2
        return t2
    new = [dict(st, tips=[moved(t) for t in st.get("tips", [])],
                tip_length=float(st.get("tip_length") or 0.1) * H / H2, _orig=st) for st in sets]
    print(f"  [사진 세우기] 사진 전체를 {turn:.1f}도 돌려 팁 축을 세로로 맞췄어요")
    return out, new, turn


def inspect_set_safe(cr, inspect=None):
    """세로로 세운 세트 사진 -> luna 세트 확인 결과 (손톱 끝 위/아래 · 모양 · 팁 위치와 크기 · 기준 팁) 또는 None."""
    if not inspect:
        return None
    try:
        data = inspect(cr)
    except Exception as e:
        print(f"  ! 세트 확인(luna) 실패 - 세트 찾기 결과로 진행: {type(e).__name__}: {str(e)[:150]}")
        return None
    tips = [t for t in (data or {}).get("tips") or []
            if all(isinstance(t.get(k), (int, float)) for k in ("x", "top", "bottom", "w"))]
    return dict(data, tips=tips) if len(tips) >= 2 else None


def set_tip_votes(hints, data):
    """세트 하나 -> 손톱 끝이 위라는 표 (위 표 수, 아래 표 수). luna 세트 확인이 있으면 그 판단(팁 개수만큼),
    없으면 세트 찾기 때의 끝 · 뿌리 점."""
    if data:
        n = len(data["tips"])
        return (n, 0) if data.get("free_edge_at_top") else (0, n)
    vs = [e[1] - b[1] for e, b in zip(hints.get("ends") or [], hints.get("bases") or []) if e and b]
    return sum(1 for v in vs if v < 0), sum(1 for v in vs if v > 0)


def orient_set(cr, hints, data, up):
    """세로로 세운 세트 사진 + hints + luna 세트 확인 결과 + 사진 전체의 손톱 끝 방향(up) -> (세트 사진, 새 hints).
    up=False(사진 전체에서 손톱 끝이 아래)면 상하 거울 뒤집기 - 같은 사진의 모든 세트에 똑같이 (세트마다 따로 정하지 않아요).
    위아래만 바뀌고 왼쪽 -> 오른쪽 순서는 그대로예요. 팁 위치 · 크기는 luna 가 이 세트 사진에서 잰 값으로 바꿔요."""
    W, H = cr.size
    h = dict(hints)
    if data:
        cl = lambda v: max(0.0, min(1.0, float(v)))
        pts, ends, bases, wids = [], [], [], []
        for t in data["tips"]:
            x, y0, y1 = cl(t["x"]) * W, cl(min(t["top"], t["bottom"])) * H, cl(max(t["top"], t["bottom"])) * H
            pts.append((x, (y0 + y1) / 2))
            ends.append((x, y0) if up else (x, y1))          # 손톱 끝 (사진 전체 방향대로)
            bases.append((x, y1) if up else (x, y0))         # 손톱 뿌리
            wids.append(cl(t["w"]) * W)
        lens = sorted(abs(b[1] - e[1]) for e, b in zip(ends, bases))
        ref = int(data.get("reference") or 0) - 1
        h["ref_pick"] = int(data.get("ref_sample") or 0)      # luna 가 고른 nail_ref 표본 번호 (1부터, 0 = 못 고름)
        h.update(pts=pts, ends=ends, bases=bases, wids=wids, refs=[k == ref for k in range(len(pts))],
                 len=lens[len(lens) // 2] * 1.05 or h.get("len"),
                 shape=data.get("shape") or h.get("shape"), length=data.get("length") or h.get("length"),
                 pointed=(data.get("shape") == "pointed") or bool(h.get("pointed")))
    else:                                                    # luna 확인이 없으면: 세트 찾기 점의 끝 · 뿌리를 사진 전체 방향에 맞춰요
        ends2, bases2 = [], []
        for e, b in zip(h.get("ends") or [], h.get("bases") or []):
            if e and b and ((e[1] > b[1]) if up else (e[1] < b[1])):
                e, b = b, e
            ends2.append(e); bases2.append(b)
        if ends2:
            h.update(ends=ends2, bases=bases2)
    if up:
        return cr, h
    fy = lambda p: None if p is None else (p[0], H - 1 - p[1])
    out = ImageOps.flip(cr)                                   # 상하 거울 뒤집기
    h.update(pts=[fy(p) for p in h.get("pts") or []], ends=[fy(p) for p in h.get("ends") or []],
             bases=[fy(p) for p in h.get("bases") or []], set_flipped=True)
    if h.get("hi") is not None:                               # 고해상도 원본 세트 사진도 똑같이
        h["hi"] = ImageOps.flip(h["hi"])
    return out, h


def rotate_keep(img, deg, fill=(245, 245, 245)):
    """사진을 deg 도(반시계) 돌리고 잘리지 않게 넓혀요 -> (돌린 사진, 원래 좌표 -> 새 좌표 함수)."""
    W, H = img.size
    cx, cy = W / 2, H / 2
    out = img.rotate(deg, resample=Image.BICUBIC, expand=True, fillcolor=fill)
    ncx, ncy = out.width / 2, out.height / 2
    a = math.radians(deg); ca, sa = math.cos(a), math.sin(a)
    return out, (lambda p: (ncx + (p[0] - cx) * ca + (p[1] - cy) * sa, ncy - (p[0] - cx) * sa + (p[1] - cy) * ca))


def keep_sheet_up(vx, vy):
    """손톱 끝 방향 (vx, vy) -> 팁이 세트 사진에서 세로로 놓여 있으면(세로에서 60도 안) 사진 위쪽 끝 = 손톱 끝.
    팁을 위아래로 뒤집지 않아요 (캐릭터 · 글자 · 투명한 부분이 사진에 보이는 위아래 그대로). 가로로 누운 팁은 luna 방향 그대로."""
    n = math.hypot(vx, vy) or 1.0
    if abs(vy) / n >= math.cos(math.radians(60)) and vy > 0:
        return -vx, -vy
    return vx, vy
