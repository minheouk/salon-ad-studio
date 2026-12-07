"""장면(레퍼런스) 사진이 결과 비율(4:5)과 많이 다를 때: 손톱이 모두 들어가게 먼저 잘라요.

예전: 가장자리 픽셀을 늘여서만 4:5 로 맞췄어요 (pad_to_ratio). 868x1811 처럼 아주 세로로 긴 사진은 화면의 40% 가
늘인 줄무늬가 돼서, Image-2 가 화면을 거의 새로 그리며 구도가 바뀌고 새끼손가락이 잘렸어요.
지금: 늘인 부분이 최종 화면의 max_pad 비율을 넘지 않을 만큼 긴 쪽을 잘라요 (손톱 상자 + 여유는 항상 남겨요).
자른 만큼 손톱 좌표(hand_fingers.json 의 nails · geo)도 옮겨요. 남은 차이만 예전처럼 늘여요."""

SCENE_CROP_MAX_PAD = 0.10   # 자른 뒤 늘일 부분이 최종 화면의 이 비율 이하가 되게 (0 = 자르지 않고 예전처럼 늘이기만)
SCENE_CROP_MARGIN = 0.25    # 손톱 상자 바깥 여유 = 손톱 길이(가운데 값, 픽셀)의 이 배


def _nail_points(hands, W, H):
    """보이는 손톱의 점들(비율) + 손톱 길이 가운데 값(픽셀)"""
    pts, lens = [], []
    for h in hands or []:
        pts += list((h.get("nails") or {}).values())
        for g in (h.get("geo") or {}).values():
            pts += [tuple(g["tip"]), tuple(g["base"])] + [tuple(c) for c in (g.get("box") or {}).get("corners", ())]
            lens.append((((g["tip"][0] - g["base"][0]) * W) ** 2 + ((g["tip"][1] - g["base"][1]) * H) ** 2) ** 0.5)
    return pts, sorted(lens)[len(lens) // 2] if lens else 0.05 * max(W, H)


def _window(lo, hi, size, need):
    """길이 size 안에서 [lo, hi] (픽셀)를 감싸는 길이 need 창의 시작 (손톱 가운데 기준, 사진 밖으로 안 나가게)"""
    start = (lo + hi) / 2 - need / 2
    return int(round(max(0.0, min(size - need, start))))


def _moved(hands, mv, w_scale):
    from nailshot.geometry import geo_move
    out = []
    for h in hands:
        h2 = dict(h)
        h2["nails"] = {k: mv(*p) for k, p in (h.get("nails") or {}).items()}
        h2["geo"] = {k: geo_move(g, mv, w_scale) for k, g in (h.get("geo") or {}).items()}
        out.append(h2)
    return out


def fit_scene(scene, hands, rw, rh, max_pad=SCENE_CROP_MAX_PAD):
    """-> (장면 사진, 손 좌표, 설명 또는 None). 자를 필요가 없거나 손톱 좌표가 없으면 그대로."""
    W, H = scene.size
    pts, nl = _nail_points(hands, W, H)
    if not pts or max_pad <= 0 or abs(W * rh - H * rw) <= max_pad * max(W * rh, H * rw):
        return scene, hands, None
    m = SCENE_CROP_MARGIN * nl
    if W * rh < H * rw:                         # 세로로 김 -> 위아래를 잘라요
        lo, hi = min(p[1] for p in pts) * H - m, max(p[1] for p in pts) * H + m
        need = min(H, max(W * rh / (rw * (1 - max_pad)), hi - lo))
        y0, x0, Wc, Hc = _window(lo, hi, H, need), 0, W, int(round(need))
    else:                                       # 가로로 김 -> 양옆을 잘라요
        lo, hi = min(p[0] for p in pts) * W - m, max(p[0] for p in pts) * W + m
        need = min(W, max(H * rw / (rh * (1 - max_pad)), hi - lo))
        x0, y0, Wc, Hc = _window(lo, hi, W, need), 0, int(round(need)), H
    if (Wc, Hc) == (W, H):
        return scene, hands, None
    mv = lambda x, y: ((x * W - x0) / Wc, (y * H - y0) / Hc)
    note = f"{W}x{H} -> 손톱이 모두 들어가게 {Wc}x{Hc} 로 자름 (x {x0}, y {y0})"
    return scene.crop((x0, y0, x0 + Wc, y0 + Hc)), _moved(hands, mv, W / Wc), note
