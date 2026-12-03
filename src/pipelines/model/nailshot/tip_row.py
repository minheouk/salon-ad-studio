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


def check_row(img, h):
    """luna 팁 행 위아래 확인 -> (hints(보정했으면 새 dict), 설명 또는 None)."""
    if not ROW_CHECK:
        return h, None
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

