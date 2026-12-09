"""팁 모음 사진 -> 세트 나누기 · 세우기 · 세트 사진 자르기."""
import math

from nailshot.nail_ref import NAIL_REF_ONLY, snap_nail_ref
from nailshot.prompt_text import _layout_final

SET_UPRIGHT = True        # 세트마다: 팁 축이 세로가 되게 돌려 자르고 -> luna 가 손톱 끝 위/아래 · 모양 · 크기 확인 -> 아래면 상하 거울 뒤집기

SET_ROTATE_MIN_DEG = 2.0  # 이보다 덜 기울었으면 돌리지 않아요

SET_CROP_ROTATE = False   # 세트마다 따로 돌리기 (끔: 올린 원본 사진을 통째로 한 번 돌린 뒤, 그 사진에서 세트를 그대로 잘라요)


def set_axis_turn(ends, bases):
    """팁마다 손톱 끝 · 뿌리 점 -> 팁 축이 세로가 되게 돌릴 각도 (rotate_keep 의 deg, -90~90) 또는 None.
    축은 방향이 없어서(위/아래는 나중에 luna 가) 2배 각도로 평균해요."""
    import math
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


SPLIT_MORE_ROUNDS = 1      # 세트 나누기: 처음 찾은 뒤 '찾은 세트를 하얗게 가린 사진'으로 남은 세트를 더 찾는 횟수 (0 = 끔)

SPLIT_COVER_PAD = 0.3      # 더 찾기: 찾은 세트를 가리는 직사각형 여유 (팁 길이의 배수, 팁 끝 · 뿌리 점 바깥으로)


def set_rect(st, pad=SPLIT_COVER_PAD, aspect=1.0):
    """세트 하나가 차지하는 직사각형 (사진 비율 0~1): 팁 가운데 · 끝 · 뿌리 점을 모두 감싸고 팁 길이 x pad 만큼 여유.
    aspect = 사진 세로/가로 (팁 길이는 세로 비율이라 가로 여유를 맞춰요). 팁이 없으면 None."""
    cl = lambda v: max(0.0, min(1.0, float(v)))
    xs, ys = [], []
    for t in st.get("tips", []):
        for kx, ky in (("x", "y"), ("ex", "ey"), ("bx", "by")):
            if kx in t and ky in t:
                xs.append(cl(t[kx])); ys.append(cl(t[ky]))
    if not xs:
        return None
    L = max(0.03, min(0.5, float(st.get("tip_length") or 0.1)))
    py, px = L * pad, L * pad * aspect
    return (max(0.0, min(xs) - px), max(0.0, min(ys) - py), min(1.0, max(xs) + px), min(1.0, max(ys) + py))


def cover_found_sets(img, sets):
    """찾은 세트마다 세트 전체 직사각형(팁 끝 · 뿌리 + 여유)을 하얗게 가린 사진 - 남은 세트를 다시 찾을 때만 써요.
    (예전: 팁 가운데 원만 가려서 긴 팁 끝이 남으면 luna 가 그 조각을 새 세트로 잡았어요)"""
    from PIL import ImageDraw
    out = img.convert("RGB").copy()
    W, H = out.size
    d = ImageDraw.Draw(out)
    for st in sets:
        r = set_rect(st, aspect=H / max(1, W))
        if r:
            d.rectangle((r[0] * W, r[1] * H, r[2] * W, r[3] * H), fill=(255, 255, 255))
    return out


def new_sets_only(found, more, aspect=1.0):
    """다시 찾은 세트 중 새 세트만: 팁 점의 절반 이상이 이미 찾은 세트 직사각형 안이면 같은 세트로 보고 버려요."""
    rects = [r for r in (set_rect(st, aspect=aspect) for st in found) if r]
    inside = lambda x, y: any(r[0] <= x <= r[2] and r[1] <= y <= r[3] for r in rects)
    keep = []
    for st in more or []:
        ts = [t for t in st.get("tips", []) if "x" in t and "y" in t]
        if len(ts) < 3:
            continue
        near = sum(1 for t in ts if inside(float(t["x"]), float(t["y"])))
        if near * 2 < len(ts):
            keep.append(st)
            r = set_rect(st, aspect=aspect)
            if r:
                rects.append(r)
        else:
            print(f"  세트 더 찾기: 이미 찾은 세트 자리와 겹쳐서 버림 (팁 {near}/{len(ts)}개가 기존 세트 안)")
    return keep


# 세트 간격 검증: luna 가 나눈 세트를 팁 간격으로 다시 확인해요 (luna 다시 부르지 않음 - 비용 · 시간 0)
#   같은 줄에 놓인 세트들의 팁을 줄 방향으로 늘어놓고 이웃 팁 간격을 재서, 세트 안 간격보다 확실히 넓은 곳 = 세트 경계.
#   luna 가 옆 세트 팁을 끼워 넣었거나(경계를 건넘) 같은 팁을 두 세트에 넣었으면 간격대로 다시 나눠요.
#   간격이 애매하면(부채꼴로 겹친 배치 등) luna 결과 그대로.
SET_GAP_CHECK = True
SET_GAP_SPLIT = 1.6        # 이웃 팁 간격이 보통 간격(가운데 값)의 이 배 이상이면 세트 경계
SET_GAP_CLEAR = 1.3        # 세트 안 간격은 모두 이 배 이하여야 '경계가 뚜렷' (아니면 손대지 않아요)
SET_GAP_DUP = 0.3          # 두 팁 중심이 보통 간격의 이 배보다 가까우면 같은 팁 (두 세트에 중복)


def _pca_dir(pts):
    """점들 -> 가장 길게 늘어선 방향 단위 벡터 (점이 1개 이하면 (1, 0))."""
    n = len(pts)
    if n < 2:
        return 1.0, 0.0
    mx, my = sum(p[0] for p in pts) / n, sum(p[1] for p in pts) / n
    sxx = sum((p[0] - mx) ** 2 for p in pts)
    syy = sum((p[1] - my) ** 2 for p in pts)
    sxy = sum((p[0] - mx) * (p[1] - my) for p in pts)
    a = 0.5 * math.atan2(2 * sxy, sxx - syy)
    return math.cos(a), math.sin(a)


def _xy(t, aspect):
    return float(t["x"]), float(t["y"]) * aspect


def _has_xy(t):
    return "x" in t and "y" in t


def _set_line_info(st, aspect):
    """세트 1개 -> (팁 중심 평균, 줄 방향, 팁 길이) 또는 None (팁 2개 미만)."""
    ps = [_xy(t, aspect) for t in st.get("tips", []) if _has_xy(t)]
    if len(ps) < 2:
        return None
    c = (sum(p[0] for p in ps) / len(ps), sum(p[1] for p in ps) / len(ps))
    return c, _pca_dir(ps), max(0.03, min(0.5, float(st.get("tip_length") or 0.1))) * aspect


def _same_line(a, b):
    """두 세트가 같은 줄(방향이 비슷하고 서로의 줄 위)에 놓였는지."""
    if not a or not b:
        return False
    (ci, di, Li), (cj, dj, Lj) = a, b
    if abs(di[0] * dj[0] + di[1] * dj[1]) < math.cos(math.radians(20)):
        return False
    vx, vy = cj[0] - ci[0], cj[1] - ci[1]
    return abs(di[0] * vy - di[1] * vx) < 0.7 * min(Li, Lj)


def _set_lines(sets, aspect):
    """세트들 -> 같은 줄(일직선)에 놓인 세트 번호 묶음들 (2세트 이상인 줄만). 좌표 단위 = (x, y * aspect)."""
    info = [_set_line_info(st, aspect) for st in sets]
    group = list(range(len(sets)))           # 묶음 번호 (같은 줄이면 같은 번호로 합쳐요)
    for i in range(len(sets)):
        for j in range(i + 1, len(sets)):
            if _same_line(info[i], info[j]) and group[i] != group[j]:
                old = group[j]
                group = [group[i] if g == old else g for g in group]
    lines = {}
    for i, g in enumerate(group):
        if info[i]:
            lines.setdefault(g, []).append(i)
    return [v for v in lines.values() if len(v) >= 2]


def _line_tips(sets, idx, aspect):
    """같은 줄 세트들의 팁 -> 줄 방향 순서로 [(줄 위 위치, 점, 원래 세트, 팁 dict)]."""
    pts = [_xy(t, aspect) for i in idx for t in sets[i]["tips"] if _has_xy(t)]
    d = _pca_dir(pts)
    tips = [(p[0] * d[0] + p[1] * d[1], p, i, t)
            for i in idx for t in sets[i]["tips"] if _has_xy(t) for p in [_xy(t, aspect)]]
    return sorted(tips, key=lambda r: r[0])


def _median_gap(tips):
    gaps = [math.dist(a[1], b[1]) for a, b in zip(tips, tips[1:])]
    return gaps, (sorted(gaps)[len(gaps) // 2] if gaps else 0.0)


def _drop_dups(tips, m, logs):
    """두 세트에 같은 팁(중심이 아주 가까움)이 들어갔으면 하나만 남겨요."""
    uniq = [tips[0]]
    for r in tips[1:]:
        if math.dist(r[1], uniq[-1][1]) < SET_GAP_DUP * m:
            logs.append(f"세트 {uniq[-1][2] + 1} · {r[2] + 1} 에 같은 팁이 중복 -> 하나만")
        else:
            uniq.append(r)
    return uniq


def _gap_clusters(uniq, n_sets):
    """줄 순서 팁 -> 넓은 간격에서 나눈 무리들. 경계가 뚜렷하지 않거나 세트 수와 다르면 None."""
    gaps, m = _median_gap(uniq)
    if m <= 1e-6:
        return None
    big = [k for k, g in enumerate(gaps) if g >= SET_GAP_SPLIT * m]
    small = [g for k, g in enumerate(gaps) if k not in big]
    if len(big) != n_sets - 1 or (small and max(small) > SET_GAP_CLEAR * m):
        return None
    cuts = [0] + [k + 1 for k in big] + [len(uniq)]
    clusters = [uniq[a:b] for a, b in zip(cuts, cuts[1:])]
    return clusters if all(4 <= len(c) <= 6 for c in clusters) else None


def _regroup_line(sets, idx, aspect):
    """같은 줄의 세트들(idx) -> {세트 번호: 새 팁 목록} (바꿀 게 없거나 애매하면 None) + 로그 문장들."""
    tips = _line_tips(sets, idx, aspect)
    _, m = _median_gap(tips)
    if len(tips) < 5 or m <= 1e-6:
        return None, []
    logs = []
    clusters = _gap_clusters(_drop_dups(tips, m, logs), len(idx))
    if not clusters:
        return None, []        # 경계 수가 세트 수와 다르거나 간격이 애매 -> luna 그대로
    count = {i: sum(1 for r in tips if r[2] == i) for i in idx}
    if sum(1 for c in clusters if len(c) == 5) < max(1, sum(1 for v in count.values() if v == 5)):
        return None, []        # 바로잡아도 '팁 5개 세트'가 늘지 않으면(예: 5+5 -> 4+6) luna 그대로
    # 줄 위 순서대로 1:1 (luna 세트도 팁 평균 위치 순서로)
    order = sorted(idx, key=lambda i: sum(r[0] for r in tips if r[2] == i) / max(1, count[i]))
    new = {i: [r[3] for r in c] for i, c in zip(order, clusters)}
    logs += [f"세트 {r[2] + 1} 의 팁 하나를 세트 {i + 1} 로 옮김 (이웃 세트와의 간격 기준)"
             for i, c in zip(order, clusters) for r in c if r[2] != i]
    changed = any([id(t) for t in new[i]] != [id(t) for t in sets[i]["tips"] if _has_xy(t)] for i in idx)
    return (new if changed else None), logs

def regroup_sets_by_gaps(sets, aspect=1.0):
    """luna 세트 결과 -> 팁 간격으로 확인 · 바로잡은 세트 목록 (바꾼 게 없으면 같은 목록). aspect = 사진 세로/가로."""
    if not SET_GAP_CHECK or not sets or len(sets) < 2:
        return sets
    out = [dict(st) for st in sets]
    for idx in _set_lines(sets, aspect):
        try:
            new, logs = _regroup_line(sets, idx, aspect)
        except (TypeError, ValueError, KeyError):
            continue
        if not new:
            continue
        for i, tl in new.items():
            out[i]["tips"] = tl
            out[i]["regrouped"] = True
        for s in dict.fromkeys(logs):
            print("  세트 간격 확인: " + s)
    return out


# 중복 세트 제거: luna 가 같은 줄을 세트 두 개로 답하면(첫 응답 안에서) 가격 배지가 두 개 겹쳐 붙었어요.
#   new_sets_only 는 '세트 더 찾기'에서 새로 찾은 세트만 걸러서, 첫 응답 안의 중복은 그대로 지나갔어요.
#   팁 중심이 대부분 같은 자리인 두 세트는 하나만 남겨요 (luna 다시 부르지 않음 - 비용 · 시간 0)
SET_DUP_CHECK = True
SET_DUP_SHARE = 0.5        # 작은 세트 팁의 이 비율 이상이 다른 세트 팁과 같은 자리면 중복 세트
SET_DUP_NEAR = 0.5         # 같은 자리 = 팁 중심 거리가 팁 간격(팁마다 가장 가까운 팁까지 거리의 가운데 값)의 이 배 이내


def _tip_spacing(pts):
    """팁 간격의 대푯값: 팁마다 가장 가까운 다른 팁까지 거리의 가운데 값 (팁 2개 미만이면 0)."""
    if len(pts) < 2:
        return 0.0
    near = sorted(min(math.dist(p, q) for k, q in enumerate(pts) if k != i) for i, p in enumerate(pts))
    return near[len(near) // 2]


def _shared_share(a, b):
    """팁 점 목록 a 중 b 의 어느 팁과 같은 자리인 비율 (0~1)."""
    spacing = [s for s in (_tip_spacing(a), _tip_spacing(b)) if s > 1e-6]
    if not a or not b or not spacing:
        return 0.0
    near = SET_DUP_NEAR * min(spacing)
    return sum(1 for p in a if min(math.dist(p, q) for q in b) <= near) / len(a)


def _dup_loser(sets, pts, i, j):
    """세트 i, j 가 중복이면 버릴 세트 번호 (팁 적은 쪽 -> 온전하지 않은 쪽 -> 뒤에 나온 쪽), 아니면 None."""
    small, big = (i, j) if len(pts[i]) <= len(pts[j]) else (j, i)
    if _shared_share(pts[small], pts[big]) < SET_DUP_SHARE:
        return None
    rank = lambda k: (len(pts[k]), bool(sets[k].get("complete", True)), -k)
    return min((i, j), key=rank)


def drop_duplicate_sets(sets, aspect=1.0):
    """luna 세트 결과 -> 같은 팁들을 가진 중복 세트를 뺀 목록 (없으면 같은 목록). aspect = 사진 세로/가로."""
    if not SET_DUP_CHECK or not sets or len(sets) < 2:
        return sets
    pts = [[_xy(t, aspect) for t in st.get("tips", []) if _has_xy(t)] for st in sets]
    drop = set()
    for i in range(len(sets)):
        for j in range(i + 1, len(sets)):
            loser = None if i in drop or j in drop else _dup_loser(sets, pts, i, j)
            if loser is not None:
                drop.add(loser)
                print(f"  중복 세트 확인: 세트 {i + 1} · {j + 1} 이 같은 팁들이라 세트 {loser + 1} 을 뺐어요")
    return [st for k, st in enumerate(sets) if k not in drop]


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
    from PIL import ImageFont
    for f in ("C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/malgun.ttf",
              "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(f, size)
        except Exception:
            pass
    return ImageFont.load_default()


def _clamp01(v):
    return max(0.0, min(1.0, float(v)))


def _set_points(st, W, H):
    """세트 인식 결과 -> 팁마다 (중심, 손톱 끝, 뿌리, 폭, 기준 팁인지) 목록 (세트 사진 픽셀)."""
    tips = [t for t in st.get("tips", []) if "x" in t and "y" in t]
    pts = [(_clamp01(t["x"]) * W, _clamp01(t["y"]) * H) for t in tips]
    ends = [(_clamp01(t["ex"]) * W, _clamp01(t["ey"]) * H) if "ex" in t and "ey" in t else None for t in tips]
    bases = [(_clamp01(t["bx"]) * W, _clamp01(t["by"]) * H) if "bx" in t and "by" in t else None for t in tips]
    wids = [_clamp01(t.get("w") or 0) * H for t in tips]                 # luna: 팁마다 폭 (세트 사진 픽셀, 0 = 모름)
    try:
        ref = int(st.get("reference") or 0) - 1                   # luna: 모양 기준 팁 (luna 목록 순서, 0부터)
    except (TypeError, ValueError):
        ref = -1
    return pts, ends, bases, wids, [k == ref for k in range(len(tips))]


def _row_order(pts):
    """줄 방향(가장 먼 두 점)으로 정렬 -> 줄을 따라 이어진 순서 (손가락 순서는 똑바로 세운 뒤 tip_crops 에서)"""
    i0, i1 = max(((i, j) for i in range(len(pts)) for j in range(len(pts))),
                 key=lambda ij: (pts[ij[0]][0] - pts[ij[1]][0]) ** 2 + (pts[ij[0]][1] - pts[ij[1]][1]) ** 2)
    dx, dy = pts[i1][0] - pts[i0][0], pts[i1][1] - pts[i0][1]
    return sorted(range(len(pts)), key=lambda k: pts[k][0] * dx + pts[k][1] * dy)


ROW_END_EXT = 0.8          # 세트 사진: 줄 양 끝을 끝 팁 중심에서 팁 간격의 이 배까지만 또렷하게 (settings.yaml sheet.set_end_margin)
SET_OUTSIDE_FADE = 1.0     # 세트 사진: 줄 바깥(옆 세트 · 판)을 하얗게 덮는 정도 0~1 (예전 0.82 = 옆 세트가 흐리게 남음)
                           #   (settings.yaml sheet.set_outside_fade)


def configure_sheet(sh):
    """settings.yaml 의 sheet 설정 -> 세트 자르기 · 세트 간격 확인 값 (서버 켤 때 한 번). 범위 밖이면 가까운 값으로."""
    global ROW_END_EXT, SET_OUTSIDE_FADE, SET_GAP_CHECK, SET_GAP_SPLIT, SET_GAP_CLEAR
    sh = sh or {}

    def num(key, cur, lo, hi):
        try:
            return max(lo, min(hi, float(sh.get(key, cur))))
        except (TypeError, ValueError):
            print(f"  ! settings.yaml sheet.{key} 가 숫자가 아니라서 {cur} 를 써요")
            return cur
    ROW_END_EXT = num("set_end_margin", ROW_END_EXT, 0.55, 3.0)
    SET_OUTSIDE_FADE = num("set_outside_fade", SET_OUTSIDE_FADE, 0.0, 1.0)
    SET_GAP_CHECK = bool(sh.get("gap_check", SET_GAP_CHECK))
    SET_GAP_SPLIT = num("gap_split", SET_GAP_SPLIT, 1.2, 4.0)
    SET_GAP_CLEAR = num("gap_clear", SET_GAP_CLEAR, 1.0, SET_GAP_SPLIT - 0.1)


def _row_mask(size, pts, L):
    """세트 줄(팁 중심을 이은 굵은 선) 마스크 - 줄만 또렷하게 남길 자리."""
    from PIL import Image, ImageDraw, ImageFilter
    (x0, y0), (x1, y1) = pts[0], pts[-1]
    n = math.hypot(x1 - x0, y1 - y0) or 1.0
    ux, uy = (x1 - x0) / n, (y1 - y0) / n
    steps = sorted(math.dist(a, b) for a, b in zip(pts, pts[1:]))
    # 줄 양 끝: 예전엔 끝 팁 중심에서 팁 길이만큼(0.3L + 원 0.72L) 또렷해서 옆 세트 팁이 선명하게 끼었어요.
    #   팁이 3개 이상이면 줄 방향으로는 팁 간격의 ROW_END_EXT 배까지만 (끝 팁 반폭 ≈ 간격의 0.5배 + 여유)
    end_tight = len(pts) >= 3 and steps[len(steps) // 2] > 0
    ext = ROW_END_EXT * steps[len(steps) // 2] if end_tight else 0.3 * L
    line = [(x0 - ux * ext, y0 - uy * ext)] + pts + [(x1 + ux * ext, y1 + uy * ext)]
    m = Image.new("L", size, 0)
    d = ImageDraw.Draw(m)
    r = int(0.72 * L)          # 팁 끝의 투명 부분까지 또렷하게 (0.62 -> 0.72)
    d.line(line, fill=255, width=2 * r, joint="curve")
    if not end_tight:
        for x, y in (line[0], line[-1]):
            d.ellipse((x - r, y - r, x + r, y + r), fill=255)
    return m.filter(ImageFilter.GaussianBlur(max(2, L * 0.06)))


# 옆 세트 끊기: 세트 사진은 팁 가운데 줄에서 위아래로 팁 길이의 0.72배까지 또렷하게 남겨요. 줄 간격이 좁은 사진은
#   그 안에 위 · 아래 줄 팁 끝이 들어와서, luna 세트 확인이 1세트는 위 줄 팁 끝을, 2세트는 아래 줄 팁까지를 이 줄로 봤어요
#   (실험 20261207_162221: luna 위 55 · 아래 243 -> 실제 98 · 252 / luna 182 · 304 -> 실제 101 · 269).
#   다른 세트 줄(팁 가운데를 이은 선)에 더 가까운 자리는 하얗게 = 두 줄의 가운데 선에서 끊어요 (팁 끝 좌표는 안 써요)
SET_NEIGHBOR_CUT = True


def _poly_dist(xx, yy, pts):
    """픽셀마다 점들을 이은 꺾은선까지 거리"""
    import numpy as np
    d = np.full(xx.shape, np.inf, np.float32)
    for (ax, ay), (bx, by) in (list(zip(pts, pts[1:])) or [(pts[0], pts[0])]):
        vx, vy = bx - ax, by - ay
        t = np.clip(((xx - ax) * vx + (yy - ay) * vy) / ((vx * vx + vy * vy) or 1.0), 0, 1)
        d = np.minimum(d, np.hypot(xx - ax - t * vx, yy - ay - t * vy))
    return d


def _neighbor_keep(box, own, others):
    """잘라낼 상자 안에서 이 세트 줄이 더 가까운 자리 = 255, 다른 세트 줄이 더 가까운 자리 = 0 (L 사진) 또는 None"""
    import numpy as np
    from PIL import Image, ImageFilter
    x0, y0, x1, y1 = box
    st = max(1, min(x1 - x0, y1 - y0) // 160)          # 성긴 격자에서 재고 늘려요 (경계는 곧은 선이라 충분해요)
    yy, xx = np.mgrid[y0:y1:st, x0:x1:st].astype(np.float32)
    d_own = _poly_dist(xx, yy, own)
    near = np.zeros(xx.shape, bool)
    for o in others:
        if len(o) >= 2:
            near |= _poly_dist(xx, yy, o) < d_own
    if not near.any():
        return None
    keep = Image.fromarray(np.where(near, 0, 255).astype(np.uint8)).resize((x1 - x0, y1 - y0), Image.BILINEAR)
    return keep.filter(ImageFilter.GaussianBlur(1.5))


def neighbor_rows(sets, st):
    """세트 st 를 뺀 나머지 세트들의 팁 가운데 점 목록 (사진 비율) -> set_crop 에 넘겨요"""
    return [[(float(t["x"]), float(t["y"])) for t in o.get("tips", []) if "x" in t and "y" in t]
            for o in sets if o is not st]


def set_crop(img, st, others=None):
    """세트 1개(팁 중심점들) -> 그 줄만 또렷하고 둘레는 부드럽게 하얗게 한 잘라낸 사진 (세트 인식 결과). 줄을 못 만들면 None.
    others = 같은 사진의 다른 세트 팁 가운데 점들 [[(x, y) 비율], ...] -> 그 줄 쪽 자리는 하얗게 (neighbor_rows)"""
    from PIL import Image
    W, H = img.size
    pts, ends, bases, wids, refs = _set_points(st, W, H)
    if len(pts) < 2:
        return None
    H0 = H                                 # tip_length 는 원래 사진 높이 기준
    oth = [[(x * W, y * H) for x, y in o] for o in (others or []) if len(o) >= 2] if SET_NEIGHBOR_CUT else []
    turn = set_axis_turn(ends, bases) if SET_UPRIGHT and SET_CROP_ROTATE else None
    if turn is not None and abs(turn) >= SET_ROTATE_MIN_DEG:
        # 세트를 통째로 돌려 팁 축을 세로(Y축 일직선)로 -> 그 다음에 세트를 잘라요
        img, mp = rotate_keep(img, turn)
        W, H = img.size
        pts = [mp(p) for p in pts]
        ends = [mp(e) if e else None for e in ends]
        bases = [mp(b) if b else None for b in bases]
        oth = [[mp(p) for p in o] for o in oth]
    order = _row_order(pts)
    pts, ends, bases = [pts[k] for k in order], [ends[k] for k in order], [bases[k] for k in order]
    wids, refs = [wids[k] for k in order], [refs[k] for k in order]
    L = max(0.03, min(0.5, float(st.get("tip_length") or 0.1))) * H0
    # luna 가 찾은 세트 줄만 또렷하게, 둘레는 부드럽게 하얗게 (다른 세트 · 판이 섞여 보이지 않게)
    m = _row_mask((W, H), pts, L)
    bx = m.point(lambda v: 255 if v > 20 else 0).getbbox()
    if not bx:
        return None
    pad = int(0.25 * L)
    bx = (max(0, bx[0] - pad), max(0, bx[1] - pad), min(W, bx[2] + pad), min(H, bx[3] + pad))
    if min(bx[2] - bx[0], bx[3] - bx[1]) < 48:
        return None
    out = _faded_crop(img, m, bx, pts, oth)
    # 세트는 돌리지 않아요: 팁 순서 = 사진에 보이는 왼쪽 -> 오른쪽 그대로. 방향은 tip_crops 에서 팁마다 세워요
    out.info["tip_pts"] = [(x - bx[0], y - bx[1]) for x, y in pts]      # 팁을 하나씩 잘라 손가락별 참고 사진으로 써요
    out.info["tip_ends"] = [(e[0] - bx[0], e[1] - bx[1]) if e else None for e in ends]    # 팁마다 손톱 끝 - luna
    out.info["tip_bases"] = [(b[0] - bx[0], b[1] - bx[1]) if b else None for b in bases]  # 팁마다 손톱 뿌리 - luna
    out.info["tip_len"] = L
    out.info["set_turn"] = turn if turn is not None and abs(turn) >= SET_ROTATE_MIN_DEG else 0.0
    out.info["tip_wids"] = wids    # 팁마다 폭 - luna (크기 비율에 써요)
    out.info["tip_refs"] = refs    # 모양 기준 팁 표시 (True 하나) - luna
    return out


def _faded_crop(img, m, bx, pts, oth):
    """상자 bx 로 잘라 줄(m)만 또렷하게, 나머지 · 다른 세트 줄 쪽은 하얗게"""
    from PIL import Image, ImageChops
    mc = m.crop(bx)
    r = max(bx[2] - bx[0], bx[3] - bx[1]) / 2          # 이보다 먼 세트는 이 상자 안 어디서도 더 가깝지 않아요
    oth = [o for o in oth if any(bx[0] - r <= x <= bx[2] + r and bx[1] - r <= y <= bx[3] + r for x, y in o)]
    keep = _neighbor_keep(bx, pts, oth) if oth else None
    if keep is not None:
        mc = ImageChops.multiply(mc, keep)
    part = img.crop(bx)
    faded = Image.blend(part, Image.new("RGB", part.size, (245, 245, 245)), SET_OUTSIDE_FADE)
    return Image.composite(part, faded, mc)


def hi_set(hi_src, st, cr, others=None):
    """고해상도 원본(회전 보정한 사진) + 세트 인식 결과 + 보통 크기 세트 사진 -> {"hi": 고해상도 세트 사진, "hi_scale": 배율}.
    같은 세트를 같은 비율로 잘라서 좌표는 배율만 곱하면 돼요. 원본이 더 크지 않거나 실패하면 {}."""
    if hi_src is None:
        return {}
    try:
        c = set_crop(hi_src, st, others)
    except Exception:
        return {}
    if c is None or c.width <= cr.width * 1.05:
        return {}
    return {"hi": c, "hi_scale": c.width / cr.width}


SHEET_ROW_TURN = True        # 회전 보정 각도를 '세트 줄 방향'(팁 중심들을 이은 선)으로 재요. luna 의 손톱 끝 · 뿌리 점은


                             #   세트마다 들쭉날쭉해서(어떤 세트는 0도, 어떤 세트는 20도) 평균이 틀려요. 팁 중심 줄은 안정적이에요
SHEET_ROW_AXIS_MAXDIFF = 35  # 줄 방향 각도와 팁 축 각도가 이보다 크게 다르면 (팁이 줄과 수직이 아닌 사진) 팁 축 값을 써요


def _row_turn(sets, W, H):
    """세트마다 팁 중심들을 이은 줄 -> 그 줄이 가로가 되게 돌릴 각도 (rotate_keep deg, -90~90) 또는 None.
    팁 3개 이상인 세트만, 팁 수로 가중 (2배 각도 평균). 줄들이 제각각이면 None."""
    import math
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
    row = _row_turn(sets, W, H) if SHEET_ROW_TURN else None
    if row is None:
        return axis
    if axis is not None and abs(((row - axis) + 90) % 180 - 90) > SHEET_ROW_AXIS_MAXDIFF:
        print(f"  [회전 보정] 줄 방향 {row:.1f}도 / 팁 축 {axis:.1f}도가 많이 달라서 팁 축을 써요")
        return axis
    print(f"  [회전 보정] 줄 방향 {row:.1f}도로 맞춰요 (luna 팁 축 평균 {axis if axis is None else round(axis, 1)}도는 참고)")
    return row


def _sheet_axis_points(sets, W, H):
    """사진 전체의 팁마다 (손톱 끝, 뿌리) 점 (사진 픽셀). luna 가 둘 다 준 팁만."""
    ends, bases = [], []
    for st in sets or []:
        for t in st.get("tips", []):
            if all(k in t for k in ("ex", "ey", "bx", "by")):
                ends.append((_clamp01(t["ex"]) * W, _clamp01(t["ey"]) * H))
                bases.append((_clamp01(t["bx"]) * W, _clamp01(t["by"]) * H))
    return ends, bases


def sheet_turn(img, sets, force=False):
    """사진 전체 + 세트 인식 결과 -> 사진의 모든 팁 축이 세로가 되게 돌릴 각도 (rotate_keep deg). 돌릴 필요 없으면 0."""
    W, H = img.size
    ends, bases = _sheet_axis_points(sets, W, H)
    turn = robust_sheet_turn(sets, W, H, ends, bases) if SET_UPRIGHT or force else None
    return 0.0 if turn is None or abs(turn) < SET_ROTATE_MIN_DEG else turn


def _turned_set(st, mp, W, H, W2, H2):
    """세트 인식 결과 하나를 돌린 사진 좌표로 옮겨요 (_orig = 원래 결과)."""
    tips = []
    for t in st.get("tips", []):
        t2 = dict(t)
        for kx, ky in (("x", "y"), ("ex", "ey"), ("bx", "by")):
            if kx in t and ky in t:
                x, y = mp((_clamp01(t[kx]) * W, _clamp01(t[ky]) * H))
                t2[kx], t2[ky] = x / W2, y / H2
        tips.append(t2)
    return dict(st, tips=tips, tip_length=float(st.get("tip_length") or 0.1) * H / H2, _orig=st)


def straighten_sheet(img, sets, force=False):
    """사진 전체 + 세트 인식 결과 -> (Y축이 위아래로 똑바른 사진, 그 사진 기준 세트 목록, 돌린 각도).
    사진의 모든 팁 축으로 한 번만 돌려요 (세트마다 따로 X). 돌린 세트마다 "_orig" = 원래 결과 (가격표 등 원본 사진용)."""
    W, H = img.size
    ends, bases = _sheet_axis_points(sets, W, H)
    turn = robust_sheet_turn(sets, W, H, ends, bases) if SET_UPRIGHT or force else None
    if turn is None or abs(turn) < SET_ROTATE_MIN_DEG:
        return img, [dict(st, _orig=st) for st in sets], 0.0
    out, mp = rotate_keep(img, turn)
    W2, H2 = out.size
    new = [_turned_set(st, mp, W, H, W2, H2) for st in sets]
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


def inspect_tips_ok(data):
    """luna 세트 확인의 팁 위치가 쓸 만한지: 팁 3개 이상 · 값이 0~1 안 · 팁 길이(가운데 값)가 사진 높이의 20% 이상."""
    ts = (data or {}).get("tips") or []
    if len(ts) < 3:
        return False
    try:
        for t in ts:
            for k in ("x", "top", "bottom", "w"):
                v = float(t.get(k, -1))
                if v < -0.05 or v > 1.05:
                    return False
        lens = sorted(abs(float(t["bottom"]) - float(t["top"])) for t in ts)
    except (TypeError, ValueError, KeyError):
        return False
    return lens[len(lens) // 2] >= 0.2


def _ref_pick_hints(h, data):
    """luna 세트 확인의 표본 · 모양 · 길이 판단을 hints 에 넣어요."""
    h["ref_pick"] = int(data.get("ref_sample") or 0)      # luna 가 고른 nail_ref 표본 번호 (1부터, 0 = 못 고름)
    h.update(shape=data.get("shape") or h.get("shape"), length=data.get("length") or h.get("length"))
    if data.get("ref_name"):
        h.update(ref_name=data["ref_name"], luna_shape=data.get("luna_shape"), luna_length=data.get("luna_length"))


def _inspect_tip_hints(h, data, up, W, H):
    """팁 위치 · 크기는 luna 가 이 세트 사진에서 잰 값으로 바꿔요."""
    pts, ends, bases, wids = [], [], [], []
    for t in data["tips"]:
        x = _clamp01(t["x"]) * W
        y0, y1 = _clamp01(min(t["top"], t["bottom"])) * H, _clamp01(max(t["top"], t["bottom"])) * H
        pts.append((x, (y0 + y1) / 2))
        ends.append((x, y0) if up else (x, y1))          # 손톱 끝 (사진 전체 방향대로)
        bases.append((x, y1) if up else (x, y0))         # 손톱 뿌리
        wids.append(_clamp01(t["w"]) * W)
    lens = sorted(abs(b[1] - e[1]) for e, b in zip(ends, bases))
    ref = int(data.get("reference") or 0) - 1
    pointed = (data.get("shape") == "pointed") or bool(h.get("pointed"))
    h.update(pts=pts, ends=ends, bases=bases, wids=wids, refs=[k == ref for k in range(len(pts))],
             len=lens[len(lens) // 2] * 1.05 or h.get("len"))
    _ref_pick_hints(h, data)
    h["pointed"] = pointed
    h["layouts"] = [(_clamp01(t["x"]), _layout_final(t.get("layout") or [], up)) for t in data["tips"]]


def _snap_ref_hints(h):
    if NAIL_REF_ONLY and not h.get("ref_name"):      # luna 확인이 없어도 표본 중 하나로만
        sn = snap_nail_ref(h.get("shape"), h.get("length"), h.get("ref_pick"))
        if sn:
            h.update(luna_shape=h.get("shape"), luna_length=h.get("length"),
                     ref_pick=sn[0], ref_name=sn[1], shape=sn[2], length=sn[3])
    if NAIL_REF_ONLY and h.get("ref_name"):
        h["pointed"] = h.get("shape") == "pointed"


def _align_end_points(h, up):
    """luna 팁 위치가 없으면: 세트 찾기 점의 끝 · 뿌리를 사진 전체 방향에 맞춰요"""
    ends2, bases2 = [], []
    for e, b in zip(h.get("ends") or [], h.get("bases") or []):
        if e and b and ((e[1] > b[1]) if up else (e[1] < b[1])):
            e, b = b, e
        ends2.append(e)
        bases2.append(b)
    if ends2:
        h.update(ends=ends2, bases=bases2)


def _flip_set(cr, h):
    """상하 거울 뒤집기 (팁 점 · 고해상도 세트 사진도 똑같이)"""
    from PIL import ImageOps
    H = cr.size[1]
    fy = lambda p: None if p is None else (p[0], H - 1 - p[1])
    h.update(pts=[fy(p) for p in h.get("pts") or []], ends=[fy(p) for p in h.get("ends") or []],
             bases=[fy(p) for p in h.get("bases") or []], set_flipped=True)
    if h.get("hi") is not None:
        h["hi"] = ImageOps.flip(h["hi"])
    return ImageOps.flip(cr), h


def unmirror_set_photo(cr, h):
    """상하 거울 뒤집은 세트 사진(set_flipped) -> 팁마다 그 자리에서 좌우도 되돌린 사진 (= 팁마다 180도 돌리기).
    팁 하나씩 자른 사진(tip_crop.unmirror_tips)과 같은 모습이 되게 해요. 세트 사진을 통째로 좌우 뒤집으면
    왼쪽부터 엄지 ... 새끼 순서가 바뀌니, 팁마다 이웃 팁과의 가운데까지만 잘라 그 팁 중심을 축으로 뒤집어요.
    비대칭 장식(한쪽 모서리 큐빅 · 리본 등)이 원본 세트 사진에서 거울상으로 보이지 않게. 뒤집지 않은 세트면 그대로."""
    from PIL import ImageOps
    if not h.get("set_flipped"):
        return cr
    xs = sorted(p[0] for p in h.get("pts") or [] if p)
    if not xs:
        return cr
    W, H = cr.size
    out = cr.copy()
    for i, cx in enumerate(xs):
        lo = (xs[i - 1] + cx) / 2 if i else 0.0
        hi = (cx + xs[i + 1]) / 2 if i + 1 < len(xs) else float(W)
        c = int(round(cx))
        r = int(min(cx - lo, hi - cx, c, W - c))
        if r < 2:
            continue
        out.paste(ImageOps.mirror(cr.crop((c - r, 0, c + r, H))), (c - r, 0))
    return out


def orient_set(cr, hints, data, up):
    """세로로 세운 세트 사진 + hints + luna 세트 확인 결과 + 사진 전체의 손톱 끝 방향(up) -> (세트 사진, 새 hints).
    up=False(사진 전체에서 손톱 끝이 아래)면 상하 거울 뒤집기 - 같은 사진의 모든 세트에 똑같이 (세트마다 따로 정하지 않아요).
    위아래만 바뀌고 왼쪽 -> 오른쪽 순서는 그대로예요. 팁 위치 · 크기는 luna 가 이 세트 사진에서 잰 값으로 바꿔요."""
    W, H = cr.size
    h = dict(hints)
    if data and not inspect_tips_ok(data):
        print("  ! luna 세트 확인의 팁 위치가 이상해요 (범위 밖 · 너무 짧음) -> 세트 찾기 때의 팁 위치를 그대로 써요")
        data = {k: v for k, v in data.items() if k != "tips"}
        data["tips"] = []
    if data and data.get("tips"):
        _inspect_tip_hints(h, data, up, W, H)
    elif data:                                     # 팁 위치는 못 믿어도 표본 · 모양 · 길이 판단은 써요
        _ref_pick_hints(h, data)
    _snap_ref_hints(h)
    if not data or not data.get("tips"):
        _align_end_points(h, up)
    return (cr, h) if up else _flip_set(cr, h)


def rotate_keep(img, deg, fill=(245, 245, 245)):
    """사진을 deg 도(반시계) 돌리고 잘리지 않게 넓혀요 -> (돌린 사진, 원래 좌표 -> 새 좌표 함수)."""
    import math

    from PIL import Image
    W, H = img.size
    cx, cy = W / 2, H / 2
    rotated = img.convert("RGBA").rotate(deg, resample=Image.BICUBIC, expand=True,
                                          fillcolor=(0, 0, 0, 0))
    try:
        import numpy as np
        import cv2
        pixels = np.asarray(rotated).copy()
        mask = np.where(pixels[:, :, 3] < 255, 255, 0).astype(np.uint8)
        if mask.any():
            pixels[:, :, :3] = cv2.inpaint(pixels[:, :, :3], mask, 5, cv2.INPAINT_TELEA)
            pixels[mask > 0, 3] = 255
        out = Image.fromarray(pixels, "RGBA").convert(img.mode)
    except (ImportError, ModuleNotFoundError):
        import numpy as np
        source = np.asarray(img.convert("RGB"))
        border = np.concatenate((source[0], source[-1], source[:, 0], source[:, -1]), axis=0)
        bg = tuple(int(v) for v in np.median(border, axis=0))
        out = img.rotate(deg, resample=Image.BICUBIC, expand=True, fillcolor=bg if img.mode == "RGB" else fill)
    ncx, ncy = out.width / 2, out.height / 2
    a = math.radians(deg); ca, sa = math.cos(a), math.sin(a)
    return out, (lambda p: (ncx + (p[0] - cx) * ca + (p[1] - cy) * sa, ncy - (p[0] - cx) * sa + (p[1] - cy) * ca))


def keep_sheet_up(vx, vy):
    """손톱 끝 방향 (vx, vy) -> 팁이 세트 사진에서 세로로 놓여 있으면(세로에서 60도 안) 사진 위쪽 끝 = 손톱 끝.
    팁을 위아래로 뒤집지 않아요 (캐릭터 · 글자 · 투명한 부분이 사진에 보이는 위아래 그대로). 가로로 누운 팁은 luna 방향 그대로."""
    import math
    n = math.hypot(vx, vy) or 1.0
    if abs(vy) / n >= math.cos(math.radians(60)) and vy > 0:
        return -vx, -vy
    return vx, vy
