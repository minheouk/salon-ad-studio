"""luna 세트 확인이 준 팁 행의 위아래(손톱 끝 · 뿌리 높이)를 세트 사진에서 직접 재서 확인 · 보정해요.
작은 사진에서는 luna 의 위아래 판단이 실행마다 팁 길이의 10~20% 흔들리고, 한 행의 팁 5개에 거의 같은 값을 줘서
틀리면 행 전체가 같이 밀려요 (팁 위가 잘리고 아래는 빈 손톱). 팁 하나씩은 연한 팁이 배경과 비슷해 잘못 잴 수 있어서
행 전체의 가운데 값으로만 판단해요."""

ROW_CHECK = True            # luna 팁 행의 위아래를 사진에서 재서 확인 · 보정 (False = luna 값 그대로)

ROW_FIX_DIFF = 0.08         # 잰 행 위끝 · 아래끝이 luna 와 팁 길이의 이 비율 넘게 다르면 잰 값으로 바꿔요

ROW_MIN_TIPS = 3            # 잰 값이 믿을 만한 팁이 이 개수 이상일 때만 판단해요

ROW_MAX_SPREAD = 0.12       # 행 가운데 값에서 위끝(아래끝)이 팁 길이의 이 비율 넘게 벗어난 팁은 잘못 잰 것으로 보고 빼요

ROW_ON_DIFF = 10.0          # 팁 띠와 팁 사이 틈 색의 RGB 차이 합 평균이 이보다 크면 '팁이 있는 줄'


def _gap_columns(xs, k, w, W):
    """k번 팁 양옆의 팁 사이 틈 열 범위 [(x0, x1), ...] - 옆 팁과의 가운데 (맨 끝 팁은 바깥쪽으로 같은 거리)"""
    gaps = sorted(xs[j + 1] - xs[j] for j in range(len(xs) - 1))
    step = gaps[len(gaps) // 2] if gaps else 1.6 * w
    cols = []
    for j in (k - 1, k + 1):
        mx = (xs[k] + xs[j]) / 2 if 0 <= j < len(xs) else xs[k] + (0.5 * step if j > k else -0.5 * step)
        hw = max(1.0, 0.06 * step)
        x0, x1 = int(round(mx - hw)), int(round(mx + hw)) + 1
        if 0 <= x0 and x1 <= W and x1 > x0:
            cols.append((x0, x1))
    return cols


def _tip_profile(a, x, w, cols):
    """팁 축(세로) 띠의 줄마다 '팁 사이 틈 색과 다른 정도' -> 배열 (길이 = 사진 높이) 또는 None"""
    import cv2
    import numpy as np
    H, W = a.shape[:2]
    hw = max(1, int(round(0.25 * w)))
    x0, x1 = max(0, int(round(x)) - hw), min(W, int(round(x)) + hw + 1)
    if x1 - x0 < 2 or not cols:
        return None
    ref = np.median(np.concatenate([a[:, c0:c1] for c0, c1 in cols], axis=1), axis=1)      # 줄마다 틈 색
    prof = np.abs(a[:, x0:x1] - ref[:, None, :]).sum(axis=2).mean(axis=1).astype(np.float32)
    return cv2.GaussianBlur(prof.reshape(-1, 1), (1, 5), 0).ravel()


def _longest_run(on, lo, hi):
    """on(bool 배열)에서 [lo, hi] 와 가장 많이 겹치는 연속 구간 -> (시작, 끝) 또는 None"""
    best, i, n = None, 0, len(on)
    while i < n:
        if not on[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and on[j + 1]:
            j += 1
        ov = min(j, hi) - max(i, lo)
        if ov > 0 and (best is None or ov > best[0]):
            best = (ov, i, j)
        i = j + 1
    return (best[1], best[2]) if best else None


ROW_SCAN = 0.4             # luna 가로 위치 둘레를 팁 폭의 ±이 비율만큼 훑어 가장 긴 세로 구간(= 팁 가운데 열)을 써요


def _tip_run(a, x, w, cols, lo, hi):
    """x 둘레를 훑어 luna 범위 [lo, hi] 와 겹치는 가장 긴 세로 구간 -> (위, 아래) 또는 None.
    luna 가로 위치가 조금 틀려도 둥근 손톱의 가장자리 열이 아니라 가운데 열에서 재요."""
    import numpy as np
    best = None
    for dx in np.linspace(-ROW_SCAN * w, ROW_SCAN * w, 9):
        prof = _tip_profile(a, x + dx, w, cols)
        if prof is None:
            continue
        on = prof > max(ROW_ON_DIFF, 0.3 * float(np.percentile(prof, 90)))
        r = _longest_run(on, lo, hi)
        if r and (best is None or r[1] - r[0] > best[1] - best[0]):
            best = r
    return best


def measure_row(img, xs, wids, tops, bottoms):
    """세트 사진에서 팁마다 세로 범위를 재요 -> [(위, 아래) 또는 None]. luna 범위와 겹치는 구간만 봐요."""
    import numpy as np
    a = np.asarray(img.convert("RGB")).astype(np.int16)
    H, W = a.shape[:2]
    out = []
    for k, x in enumerate(xs):
        L = bottoms[k] - tops[k]
        w = float(wids[k] or 0) or 0.4 * L
        r = _tip_run(a, x, w, _gap_columns(xs, k, w, W), int(tops[k]), int(bottoms[k]))
        ok = r is not None and 0.5 * L <= r[1] - r[0] + 1 <= min(1.6 * L, H)      # 너무 짧으면(연한 팁) 못 믿어요
        out.append(r if ok else None)
    return out


def _drop_outliers(m, L):
    """행 가운데 값에서 팁 길이의 ROW_MAX_SPREAD 넘게 벗어난 팁(연한 팁을 잘못 잰 것)은 빼요"""
    mt, mb = _median([r[0] for r in m]), _median([r[1] for r in m])
    return [r for r in m if abs(r[0] - mt) <= ROW_MAX_SPREAD * L and abs(r[1] - mb) <= ROW_MAX_SPREAD * L]


def _row_values(img, h):
    """hints -> (팁 가로 위치, 위끝들, 아래끝들, 손톱 끝이 위인지) 또는 None (세로로 선 팁 행이 아니면)"""
    pts, ends, bases = h.get("pts") or [], h.get("ends") or [], h.get("bases") or []
    if len(pts) < ROW_MIN_TIPS or len(ends) != len(pts) or len(bases) != len(pts) or not all(ends) or not all(bases):
        return None
    if any(abs(e[0] - b[0]) > 0.15 * abs(e[1] - b[1]) + 1 for e, b in zip(ends, bases)):
        return None                                   # 기울어진 팁 - 세로 띠로 잴 수 없어요
    up = sum(e[1] < b[1] for e, b in zip(ends, bases)) * 2 >= len(pts)
    tops = [min(e[1], b[1]) for e, b in zip(ends, bases)]
    bots = [max(e[1], b[1]) for e, b in zip(ends, bases)]
    return [p[0] for p in pts], tops, bots, up


def _median(v):
    s = sorted(v)
    return s[len(s) // 2] if len(s) % 2 else (s[len(s) // 2 - 1] + s[len(s) // 2]) / 2


# ------------------------------------------------------------------ 팁 가로 위치
# luna 가 팁 간격을 조금 넓게 잡는 실행이 있어요 (42.png 2번 세트: 실제 0.19 ~ 0.83 -> luna 0.22 ~ 0.88).
# 오른쪽으로 갈수록 밀려 새끼 팁은 팁 폭의 1/3 이 비켜 잘리고, 진주처럼 연한 팁은 아예 빠졌어요.
# 그런 실행에서는 위아래 확인이 '믿을 만하게 잰 팁'을 팁 수보다 적게 세요 (5개 중 4개) -> 그때만 가로 위치를 다시 재요.
# 재는 방법 두 가지를 후보로 만들고, 믿을 만하게 잰 팁 수를 '늘리는' 후보만 써요 (아니면 luna 그대로):
#   ① 가장 긴 세로 구간: 둥근 팁은 가운데 열이 가장 길어요 (실제 사진에서 잘 맞음, 옆이 곧은 팁은 약함)
#   ② 좌우 테두리: 줄마다 같은 방향으로 밝기가 바뀌는 두 열(팁 왼쪽 · 오른쪽 테두리)의 가운데 (글리터는 줄마다 달라 상쇄돼요)
COL_CHECK = True            # 팁 가로 위치도 사진에서 재서 보정 (False = luna 값 그대로)
COL_SCAN = 0.5              # luna 위치 둘레를 팁 폭의 ±이 비율만큼 훑어요
COL_STEPS = 21
COL_LONG = 1.2              # ① 잰 길이가 다른 팁들 가운데 값의 이 배를 넘으면 (테두리 · 가격 글자까지 이어짐) 못 믿어요
COL_FIT_TOL = 0.25          # 잰 가운데가 팁들의 고른 간격 직선에서 팁 폭의 이 비율 넘게 벗어나면 직선 값을 써요
COL_FIX_MIN = 0.12          # 가장 많이 옮겨진 팁이 팁 폭의 이 비율을 넘을 때만 바꿔요 (작은 흔들림은 그대로)


def _col_center(a, xs, k, w, top, bot):
    """① k번 팁 둘레를 훑어 (가장 긴 세로 구간이 나오는 열들의 가운데, 그 길이) -> 못 재면 None"""
    import numpy as np
    cols = _gap_columns(xs, k, w, a.shape[1])
    runs = []
    for dx in np.linspace(-COL_SCAN * w, COL_SCAN * w, COL_STEPS):
        prof = _tip_profile(a, xs[k] + dx, w, cols)
        if prof is None:
            continue
        on = prof > max(ROW_ON_DIFF, 0.3 * float(np.percentile(prof, 90)))
        r = _longest_run(on, int(top), int(bot))
        runs.append((r[1] - r[0] if r else 0, xs[k] + dx))
    mx = max((n for n, _ in runs), default=0)
    if mx <= 0:
        return None
    good = [c for n, c in runs if n >= mx - 1]
    return sum(good) / len(good), mx


def _run_centers(a, xs, wids, tops, bots):
    """① 팁마다 가장 긴 세로 구간의 가운데 -> [x 또는 None]"""
    got = [_col_center(a, xs, k, float(wids[k] or 0) or 0.4 * (bots[k] - tops[k]), tops[k], bots[k])
           for k in range(len(xs))]
    lens = [g[1] for g in got if g]
    med = _median(lens) if lens else 0
    return [g[0] if g and g[1] <= COL_LONG * med else None for g in got]


def _edge_profile(a, top, bot):
    """줄마다 부호 있는 가로 밝기 기울기의 평균 (팁 가운데 높이 30~70%) -> 열마다 값"""
    import numpy as np
    gray = a.mean(axis=2)
    L = bot - top
    band = gray[int(top + 0.3 * L):max(int(top + 0.3 * L) + 1, int(top + 0.7 * L))]
    g = np.zeros(gray.shape[1], np.float32)
    g[1:-1] = (band[:, 2:] - band[:, :-2]).mean(axis=0) / 2
    return np.convolve(g, np.ones(3) / 3, mode="same")


def _edge_center(g, x, w):
    """② x 둘레에서 부호가 반대인 두 테두리(폭 0.7 ~ 1.3 팁 폭) 중 가장 뚜렷한 쌍의 가운데 -> x 또는 None"""
    best = None
    for left in range(max(1, int(x - w)), min(len(g) - 1, int(x + w))):
        for right in range(left + int(0.7 * w), min(len(g) - 1, left + int(1.3 * w)) + 1):
            c = (left + right) / 2
            if g[left] * g[right] >= 0 or abs(c - x) > (COL_SCAN + 0.1) * w:
                continue
            if best is None or abs(g[left] - g[right]) > best[0]:
                best = (abs(g[left] - g[right]), c)
    return best[1] if best else None


def _edge_centers(a, xs, wids, tops, bots):
    g = _edge_profile(a, _median(tops), _median(bots))
    return [_edge_center(g, x, float(wids[k] or 0) or 0.4 * (bots[k] - tops[k])) for k, x in enumerate(xs)]


def _line_fit(ks, cs):
    """고른 간격 직선 c = a + b * k (최소제곱) -> (a, b)"""
    n = len(ks)
    mk, mc = sum(ks) / n, sum(cs) / n
    var = sum((k - mk) ** 2 for k in ks) or 1.0
    b = sum((k - mk) * (c - mc) for k, c in zip(ks, cs)) / var
    return mc - b * mk, b


def _fit_cols(cs, n, w):
    """잰 가운데들 -> 고른 간격 직선으로 다듬은 n개 x (잰 값이 직선에서 크게 벗어나거나 없으면 직선 값). 모자라면 None"""
    ok = [k for k, c in enumerate(cs) if c is not None]
    if len(ok) < max(ROW_MIN_TIPS, n - 2):
        return None
    a, b = _line_fit(ok, [cs[k] for k in ok])
    line = [a + b * k for k in range(n)]
    return [cs[k] if cs[k] is not None and abs(cs[k] - line[k]) <= COL_FIT_TOL * w else line[k] for k in range(n)]


def col_candidates(img, xs, wids, tops, bots):
    """가로 위치 후보들 (① 가장 긴 세로 구간, ② 좌우 테두리) -> [x 목록]"""
    import numpy as np
    a = np.asarray(img.convert("RGB")).astype(np.int16)
    w = _median([float(v or 0) for v in wids]) or 0.4 * _median([b - t for t, b in zip(tops, bots)])
    cands = [_fit_cols(f(a, xs, wids, tops, bots), len(xs), w) for f in (_run_centers, _edge_centers)]
    W = img.size[0]
    return [c for c in cands if c and min(c) >= 0.3 * w and max(c) <= W - 0.3 * w
            and max(abs(n - x) for n, x in zip(c, xs)) > COL_FIX_MIN * w]


def _moved_hints(h, xs, new):
    h2 = dict(h)
    sh = lambda q, k: None if q is None else (q[0] + new[k] - xs[k], q[1])
    for key in ("pts", "ends", "bases"):
        h2[key] = [sh(p, k) for k, p in enumerate(h[key])]
    h2["cols_fixed"] = (list(xs), list(new))
    return h2


def check_cols(img, h):
    """luna 팁 가로 위치 확인 -> (hints(보정했으면 새 dict), 설명 또는 None).
    믿을 만하게 잰 팁이 팁 수보다 적을 때만 후보를 만들고, 그 수를 가장 많이 늘리는 후보만 써요."""
    rv = _row_values(img, h) if COL_CHECK else None
    if rv is None or len(rv[0]) < ROW_MIN_TIPS + 1:
        return h, None
    xs, tops, bots, _ = rv
    n0 = reliable_tips(img, h)
    if n0 >= len(xs):
        return h, None
    best = None
    for new in col_candidates(img, xs, h.get("wids") or [0] * len(xs), tops, bots):
        h2 = _moved_hints(h, xs, new)
        n1 = reliable_tips(img, h2)
        if n1 > n0 and (best is None or n1 > best[0]):
            best = (n1, h2, new)
    if best is None:
        return h, None
    W = img.size[0]
    return best[1], (f"luna 가로 {[round(float(x) / W, 2) for x in xs]} -> 사진에서 잰 값 "
                     f"{[round(float(x) / W, 2) for x in best[2]]} (믿을 만하게 잰 팁 {n0}개 -> {best[0]}개)")


def reliable_tips(img, h):
    """세로 범위를 믿을 만하게 잰 팁 수 (위아래 확인과 같은 기준)"""
    rv = _row_values(img, h)
    if rv is None:
        return 0
    xs, tops, bots, _ = rv
    m = [r for r in measure_row(img, xs, h.get("wids") or [0] * len(xs), tops, bots) if r]
    return len(_drop_outliers(m, _median([b - t for t, b in zip(tops, bots)]))) if m else 0


def check_row(img, h):
    """luna 팁 행 확인: 가로 위치(가운데 열) 먼저, 그다음 위아래 -> (hints(보정했으면 새 dict), 설명 또는 None)."""
    if not ROW_CHECK:
        return h, None
    h, col_note = check_cols(img, h)
    h, note = _check_row_v(img, h)
    if col_note:
        note = f"[가로] {col_note}" + (f" / [위아래] {note}" if note else "")
    return h, note


def _check_row_v(img, h):
    """luna 팁 행 위아래 확인 -> (hints(보정했으면 새 dict), 설명 또는 None)."""
    rv = _row_values(img, h)
    if rv is None:
        return h, None
    xs, tops, bots, up = rv
    m = [r for r in measure_row(img, xs, h.get("wids") or [0] * len(xs), tops, bots) if r]
    L = _median([b - t for t, b in zip(tops, bots)])
    m = _drop_outliers(m, L) if m else m
    if len(m) < ROW_MIN_TIPS or L < 8:
        return h, f"믿을 만하게 잰 팁 {len(m)}개 - luna 그대로"
    mt, mb = [r[0] for r in m], [r[1] + 1 for r in m]
    T, B, t0, b0 = _median(mt), _median(mb), _median(tops), _median(bots)
    note = f"luna 위 {t0:.0f} · 아래 {b0:.0f} / 사진에서 잰 값 위 {T:.0f} · 아래 {B:.0f} (팁 {len(m)}개, 팁 길이 {L:.0f}px)"
    if abs(T - t0) <= ROW_FIX_DIFF * L and abs(B - b0) <= ROW_FIX_DIFF * L:
        return h, note + " -> luna 그대로"
    h2 = dict(h)
    h2["pts"] = [(x, (T + B) / 2) for x in xs]
    h2["ends"] = [(x, T if up else B) for x in xs]
    h2["bases"] = [(x, B if up else T) for x in xs]
    h2["len"] = (B - T) * 1.05
    h2["row_fixed"] = (t0, b0, T, B)
    return h2, note + " -> 잰 값으로 바꿨어요"

