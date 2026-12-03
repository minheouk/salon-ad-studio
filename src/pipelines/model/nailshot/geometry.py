"""손톱 자리(끝 · 뿌리 · 상자) 계산과 방향 문장."""
from nailshot.config import FINGERS
from nailshot.prompts_image import ORIENT_LAID_EN, ORIENT_RELATIVE_EN


def geo_redirect(g, W, H, new_base, new_dir):
    """손톱 자리 g 를 큐티클 new_base(픽셀) · 방향 new_dir 로 옮겨요 (길이 · 폭 그대로, 상자도 같이 돌리고 옮겨요)."""
    import math

    import numpy as np
    b = np.array([g["base"][0] * W, g["base"][1] * H])
    tp = np.array([g["tip"][0] * W, g["tip"][1] * H])
    L = float(np.hypot(*(tp - b)))
    if L < 2:
        return g
    a0 = math.atan2(*(tp - b)[::-1])
    a1 = math.atan2(new_dir[1], new_dir[0])
    c, s = math.cos(a1 - a0), math.sin(a1 - a0)
    R = np.array([[c, -s], [s, c]])
    nb = np.array(new_base, float)
    mv = lambda q: R @ (np.array(q, float) - b) + nb
    out = dict(g)
    out["base"] = tuple(float(v) for v in nb / [W, H])
    out["tip"] = tuple(float(v) for v in mv(tp) / [W, H])
    if g.get("box"):
        out["box"] = dict(g["box"], corners=tuple(tuple(float(v) for v in mv((x * W, y * H)) / [W, H])
                                                  for x, y in g["box"]["corners"]))
    return out


def _dir_word(dx, dy):
    """픽셀 방향 (dx, dy, y 는 아래로 +) -> 'LEFT', 'UP-RIGHT' 같은 사진 기준 방향."""
    import math
    a = math.degrees(math.atan2(-dy, dx)) % 360
    return ("RIGHT", "UP-RIGHT", "UP", "UP-LEFT", "LEFT", "DOWN-LEFT", "DOWN", "DOWN-RIGHT")[int((a + 22.5) // 45) % 8]


def _orient_finger(k, g, W, H, tip_names, preturned):
    """손가락 하나의 손톱 방향 문장 (손톱 자리가 없으면 None)."""
    if not g:
        return None
    dx, dy = (g["tip"][0] - g["base"][0]) * W, (g["tip"][1] - g["base"][1]) * H
    if abs(dx) + abs(dy) < 1:
        return None
    name = (tip_names or {}).get(k, "its tip")
    if preturned:
        return f"{FINGERS[k - 1]}: its fingertip end points {_dir_word(dx, dy)} in image 1, and {name} is already turned that way"
    return (f"{FINGERS[k - 1]}: its fingertip end points {_dir_word(dx, dy)} in image 1, so the TOP of "
            f"{name} points {_dir_word(dx, dy)}")


def orient_text(geos, fingers, W, H, tip_names=None, laid=True, preturned=False):
    """프롬프트용: 손가락마다 손톱이 사진에서 어느 쪽을 향하는지 (뿌리 -> 끝) + 캐릭터 · 글자를 그 방향으로 눕히라는 규칙.
    geos: [{손가락 번호: {"tip", "base", ...}}] (손마다), W, H = 그 사진(이미지 1)의 픽셀 크기.
    tip_names: {손가락 번호: '이미지 N'} - 팁 사진 이름 (없으면 'its tip')."""
    parts = []
    for hi, geo in enumerate(geos or []):
        seen = [x for x in (_orient_finger(k, (geo or {}).get(k), W, H, tip_names, preturned) for k in fingers) if x]
        if seen:
            parts.append((f"hand {hi + 1}: " if len(geos) > 1 else "") + "; ".join(seen))
    if not parts:
        return ""
    if preturned:
        return (" DIRECTION OF EACH DESIGN (measured from image 1): " + " | ".join(parts) + ". The per-finger tip "
                "images are ALREADY rotated to match their nail in image 1: copy each design onto its nail in exactly the "
                "orientation you see it - what lies toward the free edge in the tip image lies toward that nail's "
                "fingertip end, what lies toward the cuticle stays at the cuticle (e.g. a pattern only near the free "
                "edge stays at the fingertip end, never at the cuticle). Do NOT rotate, flip or turn any design or "
                "character upright again - only scale and curve it with the nail." + ORIENT_RELATIVE_EN)
    return (" DIRECTION OF EACH DESIGN (measured from image 1): " + " | ".join(parts) + ". Turn each whole tip "
            "design WITH its nail - including every character, animal face, letter, bow and motif on it: what is at the "
            "top of the tip image goes to the fingertip end, so on a nail pointing LEFT a cat face lies on its side "
            "with the top of its head to the LEFT, and on a nail pointing DOWN it is upside down. NEVER turn a "
            "character or motif upright to the viewer, never re-draw it in another direction or size, and never "
            "re-draw it in a different style - keep its exact drawing, only rotated, scaled and curved with the nail."
            + ORIENT_RELATIVE_EN + (ORIENT_LAID_EN if laid else ""))


def geo_points(g):
    """손톱 자리의 대표 점들 (사진 비율): 끝 · 뿌리 + 상자 꼭짓점 (자르기 · 가리지 않기 계산용)."""
    return [g["tip"], g["base"]] + list((g.get("box") or {}).get("corners") or ())


def geo_move(g, mv, w_scale=1.0):
    """손톱 자리를 다른 틀로 옮겨요 (mv: 비율 점 -> 비율 점). 상자 꼭짓점도 같이."""
    out = {"tip": mv(*g["tip"]), "base": mv(*g["base"])}
    if "w" in g:
        out["w"] = g["w"] * w_scale
    if g.get("box"):
        out["box"] = dict(g["box"], corners=tuple(mv(*c) for c in g["box"]["corners"]))
    return out


def side_view_text(geos, fingers, tip_names=None):
    """프롬프트용: 일부만 보이는 손톱(옆모습 엄지 등)을 둥근 손톱으로 다시 그리라는 지시. 없으면 ''."""
    names = []
    for geo in geos or []:
        for k in fingers:
            g = (geo or {}).get(k)
            if g and box_part(g):
                n = f"the {FINGERS[k - 1]}" + (f" ({tip_names[k]})" if tip_names and k in tip_names else "")
                if n not in names:
                    names.append(n)
    if not names:
        return ""
    return (" SIDE-VIEW NAIL - " + " and ".join(names) + ": this finger is seen from the SIDE, so in image 1 only "
            "part of its nail is visible as a narrow strip along the top edge of the finger. Re-render it as a real, "
            "curved nail plate seen from the side: it sits flush on the fingertip and follows the finger's contour, "
            "with a visible cuticle and side wall; the design wraps around the curve and is foreshortened (narrower) "
            "toward the far edge that turns away from the camera, with soft shading and a highlight along the curve, "
            "like the thumbnail in a real side-view photo. It must NOT look like a flat sticker, card or slab standing "
            "off the finger and must not float above the skin. For this nail you may correct the laid outline and "
            "length to the thumb's real nail shape seen from this angle. Keep the same colors, finish and motifs "
            "(part of the design may be hidden around the curve).")


def box_part(g):
    """일부만 보이는 손톱(엄지 옆모습 등)이면 True - 상자 = 보이는 부분, visible = 손톱 전체 폭 중 보이는 비율."""
    return bool(g.get("box")) and g["box"].get("visible", 1.0) < 0.999


def box_px(g, W, H, grow=1.0, widen=1.0, base_inset=0.0, full=False):
    """상자 꼭짓점 (픽셀) [뿌리쪽1, 뿌리쪽2, 끝쪽2, 끝쪽1]. grow = 가운데 기준 폭 · 길이 확대,
    widen = 폭만 확대, base_inset = 뿌리쪽 변을 끝쪽으로 이만큼(길이 비율) 당겨요.
    full = 일부만 보이는 손톱이면 가려진 쪽(hidden_side)으로 넓힌 '손톱 전체' 상자."""
    import numpy as np
    P = np.array([(x * W, y * H) for x, y in g["box"]["corners"]], np.float64)
    if full and box_part(g):
        v = g["box"]["visible"]
        if g["box"].get("hidden_side", 2) == 2:
            P[1], P[2] = P[0] + (P[1] - P[0]) / v, P[3] + (P[2] - P[3]) / v
        else:
            P[0], P[3] = P[1] + (P[0] - P[1]) / v, P[2] + (P[3] - P[2]) / v
    if base_inset:
        P[0] += (P[3] - P[0]) * base_inset
        P[1] += (P[2] - P[1]) * base_inset
    b, t = (P[0] + P[1]) / 2, (P[3] + P[2]) / 2
    c = (b + t) / 2
    u = t - b
    u = u / (float(np.hypot(*u)) or 1.0)
    for i in range(4):
        d = P[i] - c
        a = float(d @ u)
        P[i] = c + u * a * grow + (d - u * a) * grow * widen
    return P


def box_outline(g, W, H, grow=1.0, n=10):
    """상자 안 손톱 윤곽 (픽셀 다각형) - 상자 꼭짓점대로 원근 · 기울기, 끝 · 뿌리 둥글기 반영 (편집기 미리보기와 같은 모양)."""
    import math

    import numpy as np
    P = box_px(g, W, H, grow, full=True)
    wpx = float(np.hypot(*((P[0] + P[3]) / 2 - (P[1] + P[2]) / 2))) or 1.0
    lpx = float(np.hypot(*((P[3] + P[2]) / 2 - (P[0] + P[1]) / 2))) or 1.0
    asp = wpx / lpx

    def rad(r):
        rs = min(0.5, r * 0.5)
        rv = rs * asp
        if rv > 0.5:
            rs, rv = rs * 0.5 / rv, 0.5
        return rs, rv
    ts, tv = rad(g["box"]["tip_round"])
    bs, bv = rad(g["box"]["base_round"])

    def at(s, v):
        return (1 - v) * ((1 - s) * P[0] + s * P[1]) + v * ((1 - s) * P[3] + s * P[2])
    pts = []
    for cs, cv_, rs, rv, a0, a1 in ((bs, bv, bs, bv, 1.5 * math.pi, math.pi),
                                    (ts, 1 - tv, ts, tv, math.pi, 0.5 * math.pi),
                                    (1 - ts, 1 - tv, ts, tv, 0.5 * math.pi, 0.0),
                                    (1 - bs, bv, bs, bv, 0.0, -0.5 * math.pi)):
        for i in range(n + 1):
            th = a0 + (a1 - a0) * i / n
            q = at(cs + rs * math.cos(th), cv_ + rv * math.sin(th))
            pts.append((float(q[0]), float(q[1])))
    if box_part(g):          # 일부만 보이면: 손톱 전체 윤곽 중 보이는 상자 안만
        return _visible_outline(pts, box_px(g, W, H, grow))
    return pts


def _visible_outline(pts, V):
    """손톱 전체 윤곽 pts 중 보이는 상자 V 안만 (못 구하면 상자 그대로)."""
    import cv2
    import numpy as np
    V = V.astype(np.float32)
    try:
        area, cut = cv2.intersectConvexConvex(cv2.convexHull(np.float32(pts)), cv2.convexHull(V))
        if area > 1 and cut is not None and len(cut) >= 3:
            return [(float(x), float(y)) for x, y in cut.reshape(-1, 2)]
    except cv2.error:
        pass
    return [(float(x), float(y)) for x, y in V]


def geo_outline(g, W, H, grow=1.0):
    """손톱 자리 -> 손톱 모양 다각형 (픽셀). 상자가 있으면 상자대로, 없으면 끝 · 뿌리 · 폭으로 그린 아몬드형."""
    if g.get("box"):
        return box_outline(g, W, H, grow)
    return nail_outline((g["tip"][0] * W, g["tip"][1] * H), (g["base"][0] * W, g["base"][1] * H), g["w"] * W, grow=grow)


def box_text(g):
    """프롬프트용: 상자로 정한 손톱의 보이는 각도 · 모양 (상자가 없으면 빈 문자열)."""
    b = (g or {}).get("box")
    if not b:
        return ""
    bits = []
    r = b.get("persp", 1.0)
    if r < 0.88:
        bits.append(f"seen at an angle, its fingertip end about {round((1 - r) * 100)}% narrower than its cuticle end "
                    "(perspective)")
    elif r > 1.12:
        bits.append(f"tilted toward the camera, its fingertip end about {round((r - 1) * 100)}% wider than its "
                    "cuticle end (perspective)")
    if b.get("visible", 1.0) < 0.999:
        c = b["corners"]
        hid = ((c[1][0] + c[2][0]) / 2, (c[1][1] + c[2][1]) / 2) if b.get("hidden_side", 2) == 2 else \
              ((c[0][0] + c[3][0]) / 2, (c[0][1] + c[3][1]) / 2)
        cx, cy = sum(q[0] for q in c) / 4, sum(q[1] for q in c) / 4
        dx, dy = hid[0] - cx, hid[1] - cy
        way = ("right" if dx > 0 else "left") if abs(dx) >= abs(dy) else ("lower" if dy > 0 else "upper")
        bits.append(f"seen from the side: only about {round(b['visible'] * 100)}% of its nail width is visible and the "
                    f"rest curves away out of view on its {way} side, so show only the matching part of the design, "
                    "wrapping around the curve - never flatten the whole design into the visible part")
    tr = b.get("tip_round", 0.8)
    bits.append("a squarish fingertip end" if tr < 0.35 else "a rounded fingertip end" if tr > 0.7
                else "a softly rounded fingertip end")
    return " (" + ", ".join(bits) + "; keep that angle and the light falling on it)"


def nail_outline(tip, base, w, grow=1.0, n=32):
    """손톱 끝 점 · 뿌리 점 · 폭 (픽셀) -> 손톱 모양 다각형 (끝 쪽은 좁아지고 뿌리 쪽은 둥근 아몬드형).
    grow: 폭 · 길이를 이만큼 키워요 (원래 손톱을 넉넉히 덮을 때)."""
    import math
    (tx, ty), (bx, by) = tip, base
    L = math.hypot(tx - bx, ty - by) or 1.0
    ux, uy = (tx - bx) / L, (ty - by) / L
    px, py = -uy, ux
    ext = (grow - 1.0) * L * 0.5
    bx, by, L = bx - ux * ext, by - uy * ext, L + 2 * ext
    hw = 0.5 * w * grow

    def half(t):          # t: 0 = 뿌리, 1 = 끝
        if t >= 0.42:
            return hw * math.sqrt(max(0.0, 1 - ((t - 0.42) / 0.58) ** 2))
        return hw * math.sqrt(0.65 + 0.35 * max(0.0, 1 - ((0.42 - t) / 0.42) ** 2))

    side1 = [(bx + ux * L * k / n + px * half(k / n), by + uy * L * k / n + py * half(k / n)) for k in range(n + 1)]
    side2 = [(bx + ux * L * k / n - px * half(k / n), by + uy * L * k / n - py * half(k / n)) for k in range(n, -1, -1)]
    return side1 + side2
