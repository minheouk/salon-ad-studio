"""팁 사진을 손톱 자리에 붙이기 (빛 · 모양 맞추기, 동그란 사진 넣기)."""
from nailshot.config import TIP_BG_COLOR
from nailshot.geometry import box_part, box_px, geo_outline, geo_points, nail_outline
from nailshot.tip_clean import TIP_MEASURE_ONLY


def _nail_box(img, geo, fingers, margin, square=False):
    W, H = img.size
    pts = [p for k in fingers if k in geo for p in geo_points(geo[k])]
    xs = [x * W for x, _ in pts]
    ys = [y * H for _, y in pts]
    if not xs:
        return img
    if square:
        side = min(min(W, H), int(max(max(xs) - min(xs), max(ys) - min(ys)) * (1 + 2 * margin)))
        cx, cy = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
        x0 = int(min(max(cx - side / 2, 0), W - side)); y0 = int(min(max(cy - side / 2, 0), H - side))
        return img.crop((x0, y0, x0 + side, y0 + side))
    mx, my = margin * W, margin * H
    return img.crop((int(max(0, min(xs) - mx)), int(max(0, min(ys) - my)),
                     int(min(W, max(xs) + mx)), int(min(H, max(ys) + my))))


def guide_paste(guide, tips, fingers, len_range=None, geo=None, soft=None):
    """참조용 손 사진에 팁을 그대로 붙인 사진 (Image-2 에 보낼 시작 그림 · 실패할 때 대신 쓰는 그림)."""
    from PIL import Image
    geo = geo or guide["geo"]
    ok = [(k, t) for k, t in zip(fingers, tips) if k in geo]
    img = Image.open(guide["path"]).convert("RGB")
    if not ok:
        return img
    tl = [clean_tip_base(t) if GUIDE_CLEAN_TIP_BASE else t for _, t in ok]
    return paste_tips(img, geo, tl, [k for k, _ in ok], len_range=len_range, soft=soft)


GUIDE_CLEAN_TIP_BASE = True   # 동그란 사진: 팁 사진 아래쪽(뿌리 쪽)에 남은 세트 사진 배경 · 그림자를 빼고 붙여요
                              #   (측정만 모드에서는 팁 상자 안을 통째로 붙여서, 뿌리 쪽에 회녹색 초승달 테두리가 생겼어요)
CLEAN_KEEP_TOP = 0.6          # 팁 상자 위쪽(손톱 끝 쪽) 이 비율은 원래 둥근 모양 그대로 (흰 팁 끝이 배경과 비슷해도 안 깎이게)


def clean_tip_base(t):
    """팁 사진 -> 뿌리 쪽 배경 · 그림자를 뺀 알파(info["paste_alpha"])와 그만큼 줄인 팁 상자(info["tip_box"])를 단 사본.
    GrabCut: 팁 가운데 = 확실한 팁, 팁 상자 밖 = 배경. 위쪽 CLEAN_KEEP_TOP 은 원래 모양 그대로.
    이상하면(너무 많이 깎이면) 원래 팁 그대로."""
    import cv2
    import numpy as np
    if not TIP_MEASURE_ONLY:          # 팁 모양 마스크를 쓰는 모드면 이미 배경이 빠져 있어요
        return t
    a0, box = tip_alpha(t)
    if a0 is None:
        return t
    try:
        rgb = np.ascontiguousarray(np.asarray(t.convert("RGB")))
        h, w = a0.shape
        x0, y0, x1, y1 = box
        m = np.full((h, w), cv2.GC_BGD, np.uint8)
        m[a0 > 0] = cv2.GC_PR_FGD
        ek = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int((x1 - x0) * 0.45) | 1, int((y1 - y0) * 0.30) | 1))
        m[cv2.erode((a0 > 0).astype(np.uint8), ek) > 0] = cv2.GC_FGD
        bgd, fgd = np.zeros((1, 65)), np.zeros((1, 65))
        cv2.grabCut(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), m, None, bgd, fgd, 5, cv2.GC_INIT_WITH_MASK)
        fg = ((m == cv2.GC_FGD) | (m == cv2.GC_PR_FGD)).astype(np.uint8)
        n, lab, st, _ = cv2.connectedComponentsWithStats(fg)
        if n < 2:
            return t
        comp = (lab == 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA]))).astype(np.uint8)
        cnt, _ = cv2.findContours(comp, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        mm = np.zeros_like(comp)
        cv2.fillPoly(mm, [cv2.convexHull(max(cnt, key=cv2.contourArea))], 1)
        mm = cv2.erode(mm, np.ones((3, 3), np.uint8))
        mm[:int(y0 + CLEAN_KEEP_TOP * (y1 - y0))] = 1
        mm = (cv2.GaussianBlur(mm.astype(np.float32), (0, 0), 2.0) > 0.5) & (a0 > 0)
        rows = np.where(mm.any(1))[0]
        if not len(rows) or rows[-1] - y0 < 0.75 * (y1 - y0) or mm.sum() < 0.7 * (a0 > 0).sum():
            return t
    except cv2.error:
        return t
    out = t.copy()
    out.info = dict(t.info, paste_alpha=mm.astype(np.uint8) * 255, tip_box=(x0, y0, x1, int(rows[-1]) + 1))
    return out


GUIDE_INSET_SIZE = 0.31        # 동그란 삽입 지름 (결과 사진 가로에 대한 비율)


def add_guide_inset(img, inset, avoid=None, size=GUIDE_INSET_SIZE):
    """결과 사진 아래쪽 빈 곳(손톱을 가리지 않고 가장 밋밋한 자리)에 inset 을 동그랗게(크림색 테두리 + 그림자) 넣어요.
    avoid: 가리면 안 되는 점들 (사진 비율 0~1, 손톱 끝 · 뿌리)."""
    import cv2
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter
    img = img.convert("RGB")
    W, H = img.size
    D = int(W * size)
    ring = max(3, int(D * 0.022))
    m = int(W * 0.035)
    g = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2GRAY).astype(np.float32)
    mag = np.abs(cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3)) + np.abs(cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3))
    yy, xx = np.mgrid[0:H, 0:W]
    pts = [(x * W, y * H) for x, y in (avoid or [])]
    R = D / 2 + ring
    cands = []          # (선호도 벌점, 중심) - 아래쪽 먼저
    for fx, pref in ((1.0, 0.0), (0.0, 0.0), (0.5, 0.15)):
        cands.append((pref, (m + R + fx * (W - 2 * (m + R)), H - m - R)))
    for fy in (0.72, 0.6):
        for fx in (1.0, 0.0):
            cands.append((0.35 + (0.72 - fy), (m + R + fx * (W - 2 * (m + R)), fy * H)))
    best = None
    for pref, (cx, cy) in cands:
        hit = sum(1 for px, py in pts if (px - cx) ** 2 + (py - cy) ** 2 < (R * 1.12) ** 2)
        inside = (xx - cx) ** 2 + (yy - cy) ** 2 < R ** 2
        busy = float(mag[inside].mean()) / 255.0
        score = hit * 10 + busy + pref
        if best is None or score < best[0]:
            best = (score, cx, cy, hit)
    _, cx, cy, hit = best
    if hit:
        print(f"  ! 동그란 예시가 손톱 {hit}개를 조금 가려요 (빈 곳이 부족해요)")
    x0, y0 = int(cx - R), int(cy - R)
    S = 2 * int(R)
    # 그림자
    sh = Image.new("L", (W, H), 0)
    ImageDraw.Draw(sh).ellipse((x0, y0 + ring, x0 + S, y0 + S + ring), fill=110)
    sh = sh.filter(ImageFilter.GaussianBlur(max(4, ring * 3)))
    out = Image.composite(Image.new("RGB", (W, H), (60, 50, 45)), img, sh)
    # 크림색 테두리 + 안쪽 사진 (4배로 그려 줄여서 가장자리를 매끈하게)
    k = 4
    big = Image.new("L", (S * k, S * k), 0)
    ImageDraw.Draw(big).ellipse((0, 0, S * k - 1, S * k - 1), fill=255)
    disc = big.resize((S, S), Image.LANCZOS)
    out.paste(Image.new("RGB", (S, S), (246, 240, 230)), (x0, y0), disc)
    d_in = S - 2 * ring
    big = Image.new("L", (d_in * k, d_in * k), 0)
    ImageDraw.Draw(big).ellipse((0, 0, d_in * k - 1, d_in * k - 1), fill=255)
    out.paste(inset.convert("RGB").resize((d_in, d_in), Image.LANCZOS), (x0 + ring, y0 + ring),
              big.resize((d_in, d_in), Image.LANCZOS))
    return out


# ---------------------------------------------------------------------------------------------- 팁 직접 붙이기
# 잘라 세운 팁 사진(디자인 그대로)을 레퍼런스 사진의 손톱 자리에 그대로 붙여요 - 이미지 모델이 다시 그리지 않아요.
#   손톱 자리 = nailhand/nail_positions.json 의 손가락마다 tip(손톱 끝 점) · base(손톱 뿌리 점) · w(폭), 모두 사진 비율 0~1
#   팁 사진의 위쪽 끝(손톱 끝) -> tip, 아래쪽 끝(손톱 뿌리) -> base, 팁 폭 -> w. 팁 모양 바깥은 원래 사진 그대로
TIP_PASTE_WIDEN = 1.06

TIP_RELIGHT = True        # 붙인 팁에 레퍼런스 손톱의 빛(명암 · 반사광)을 반영

TIP_FIT_NAIL = True       # 팁 윤곽 대신 레퍼런스의 원래 손톱 모양에 맞춰 채워요 (그림은 그대로, 바탕색을 손톱 끝까지 이어서)      # 팁을 손톱 폭보다 이만큼 넓게 (원래 손톱 색이 가장자리에 남지 않게)

TIP_PASTE_BASE_INSET = 0.04  # 팁 아래쪽 끝을 손톱 뿌리(base)에서 손톱 길이의 이만큼 안쪽에 (피부 위로 넘지 않게)


def tip_alpha(t):
    """세운 팁 사진 -> (팁 모양 알파 0~255 배열, 팁이 차지하는 상자 (x0, y0, x1, y1)).
    배경 따기(GrabCut 등) 없이, 자를 때 잰 팁 상자(info["tip_box"]) 안에 둥근 네모(초타원)를 그려요.
    상자가 없으면 자르는 규칙대로 가운데(가로 80% · 세로 89%)를 팁 자리로 봐요."""
    import numpy as np
    w, h = t.size
    box = t.info.get("tip_box") or (0.10 * w, 0.055 * h, 0.90 * w, 0.945 * h)
    x0, y0 = max(0, int(round(box[0]))), max(0, int(round(box[1])))
    x1, y1 = min(w, int(round(box[2]))), min(h, int(round(box[3])))
    if x1 - x0 < 2 or y1 - y0 < 2:
        return None, None
    pa = t.info.get("paste_alpha")           # clean_tip_base 가 뿌리 쪽 배경을 뺀 알파 (동그란 사진)
    if isinstance(pa, np.ndarray) and pa.shape == (h, w) and pa.any():
        return pa, (x0, y0, x1, y1)
    mk = t.info.get("tip_mask")              # tip_clean 이 딴 팁 모양이 있으면 그대로 (측정만 모드면 안 써요)
    if not TIP_MEASURE_ONLY and isinstance(mk, np.ndarray) and mk.shape == (h, w) and mk.any():
        return (mk > 127).astype(np.uint8) * 255, (x0, y0, x1, y1)
    yy, xx = np.mgrid[0:h, 0:w]
    cx, cy, rx, ry = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2 + 0.5, (y1 - y0) / 2 + 0.5
    a = ((np.abs((xx - cx) / rx) ** 3 + np.abs((yy - cy) / ry) ** 3) <= 1.0).astype(np.uint8) * 255
    return a, (x0, y0, x1, y1)


def tip_flat(t, bg=TIP_BG_COLOR):
    """(예전 RGBA 팁용) -> 단색 배경 RGB. 단색 배경으로 처리한 RGB 팁은 그대로."""
    from PIL import Image
    if t.mode != "RGBA":
        return t
    base = Image.new("RGB", t.size, bg)
    base.paste(t.convert("RGB"), (0, 0), t.getchannel("A").point(lambda v: 255 if v > 0 else 0))
    return base


def nail_ref_mask(src, tip, base, w, outline=None):
    """레퍼런스 사진(src, RGB 배열)에서 원래 손톱 모양 (0/255 배열). JSON 의 손톱 끝 · 뿌리 · 폭 둘레에서 GrabCut.
    이상하면(너무 작거나 큼) JSON 으로 그린 손톱 모양으로 대신해요."""
    import cv2
    import numpy as np
    H, W = src.shape[:2]
    def poly(g):            # outline(grow) -> 다각형 (상자가 있으면 상자 모양)
        return np.int32(np.round(outline(g) if outline else nail_outline(tip, base, w, grow=g)))
    base_m = np.zeros((H, W), np.uint8)
    cv2.fillPoly(base_m, [poly(1.0)], 255)
    outer = poly(1.45)
    x0, y0 = max(0, outer[:, 0].min() - 4), max(0, outer[:, 1].min() - 4)
    x1, y1 = min(W, outer[:, 0].max() + 5), min(H, outer[:, 1].max() + 5)
    if x1 - x0 < 12 or y1 - y0 < 12:
        return base_m
    m = np.full((y1 - y0, x1 - x0), cv2.GC_BGD, np.uint8)
    off = np.array([x0, y0])
    cv2.fillPoly(m, [outer - off], cv2.GC_PR_BGD)
    cv2.fillPoly(m, [poly(1.0) - off], cv2.GC_PR_FGD)
    cv2.fillPoly(m, [poly(0.55) - off], cv2.GC_FGD)
    try:
        bgd, fgd = np.zeros((1, 65)), np.zeros((1, 65))
        cv2.grabCut(cv2.cvtColor(np.ascontiguousarray(src[y0:y1, x0:x1]), cv2.COLOR_RGB2BGR), m, None, bgd, fgd, 4,
                    cv2.GC_INIT_WITH_MASK)
    except cv2.error:
        return base_m
    fg = ((m == cv2.GC_FGD) | (m == cv2.GC_PR_FGD)).astype(np.uint8)
    k = max(3, int(w / 14)) | 1
    fg = cv2.morphologyEx(fg, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    fg = cv2.morphologyEx(fg, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    n, lab = cv2.connectedComponents(fg)
    cy, cx = int((tip[1] + base[1]) / 2 - y0), int((tip[0] + base[0]) / 2 - x0)
    c = lab[min(max(cy, 0), lab.shape[0] - 1), min(max(cx, 0), lab.shape[1] - 1)]
    if not c:
        return base_m
    cnt, _ = cv2.findContours((lab == c).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    hull = cv2.convexHull(max(cnt, key=cv2.contourArea))
    area, ref = cv2.contourArea(hull), float((base_m > 0).sum())
    if not (0.6 * ref <= area <= 1.6 * ref):
        return base_m
    out = np.zeros((H, W), np.uint8)
    cv2.fillPoly(out, [hull + off], 255)
    return out


def nail_light(src, geo_px, k, outline=None):
    """레퍼런스 사진(src, RGB 배열)의 원래 손톱에서 빛을 읽어요 -> (명암 배율 HxW, 반사광 HxW) - 손톱 자리 밖은 1, 0.
    명암 = 손톱 안 밝기를 크게 흐린 것 / 평균 (빛이 오는 쪽이 밝고 반대쪽이 어두운 흐름),
    반사광 = 원래 손톱의 작은 밝은 하이라이트 (유광 반사)."""
    import cv2
    import numpy as np
    H, W = src.shape[:2]
    (tx, ty), (bx, by), w = geo_px
    poly = outline(0.92) if outline else nail_outline((tx, ty), (bx, by), w, grow=0.92)
    m = np.zeros((H, W), np.uint8)
    cv2.fillPoly(m, [np.int32(np.round(poly))], 255)
    if m.sum() < 255 * 30:
        return None, None
    L = cv2.cvtColor(src, cv2.COLOR_RGB2LAB)[..., 0].astype(np.float32)
    mf = (m > 0).astype(np.float32)
    s = max(2.0, w / 5.0)
    num = cv2.GaussianBlur(L * mf, (0, 0), s)
    den = cv2.GaussianBlur(mf, (0, 0), s) + 1e-3
    low = num / den                                       # 손톱 안만으로 흐린 밝기 (바깥 피부가 섞이지 않게)
    mean = float((low * mf).sum() / max(1.0, mf.sum()))
    shade = np.clip(low / max(1.0, mean), 0.72, 1.28)
    small = cv2.GaussianBlur(L, (0, 0), max(1.0, w / 25.0))
    spec = np.clip(small - low - 14.0, 0, None) / 70.0    # 주변보다 확 밝은 곳만 = 반사광
    spec = np.clip(spec, 0, 0.45) * mf
    # 원래 손톱이 반짝이 · 금박 · 크롬처럼 거친 질감이면 그 무늬가 팁에 옮겨오지 않게 반사광을 줄여요
    fine = L - cv2.GaussianBlur(L, (0, 0), max(1.0, w / 25.0))
    tex = float(np.sqrt((fine * fine * mf).sum() / max(1.0, mf.sum())))
    if tex > 6.0:
        spec *= max(0.0, 1.0 - (tex - 6.0) / 6.0)
    cov = float(((spec > 0.05) * mf).sum() / max(1.0, mf.sum()))
    if cov > 0.12:                                        # 하이라이트가 손톱을 넓게 덮으면 무늬로 보고 줄여요
        spec *= 0.12 / cov
    feather = cv2.GaussianBlur(mf, (0, 0), max(1.0, w / 12.0))
    shade = 1 + (shade - 1) * feather
    return shade, spec * feather


TIP_SIDE_WRAP = True        # 일부만 보이는 손톱(옆에서 본 엄지 등): 팁을 반 잘라 평평하게 붙이지 않고,


                            #   팁 전체를 보이는 상자 안에 둥근 손톱처럼 감아(먼 쪽일수록 좁게 · 어둡게) 붙여요
TIP_SIDE_SHADE = 0.30       # 돌아 들어가는 먼 쪽 가장자리를 이만큼 어둡게


def side_wrap(trgb, a, box, far_left):
    """팁 사진(배열) -> 옆에서 본 둥근 손톱처럼 가로로 감은 사진. box = 팁 상자 (x0, y0, x1, y1).
    far_left: 돌아 들어가 안 보이는 쪽이 팁 사진의 왼쪽이면 True. 화면 위치 s(0=가까운 쪽 ~ 1=먼 쪽) <- 팁 위치 u,
    s = sin(u * pi/2) (먼 쪽으로 갈수록 눌려 보여요). 상자 밖은 그대로."""
    import cv2
    import numpy as np
    h, w = a.shape[:2]
    x0, y0, x1, y1 = [int(round(v)) for v in box]
    x0, x1 = max(0, x0), min(w, x1)
    bw = x1 - x0
    if bw < 4:
        return trgb, a, None
    s = (np.arange(bw, dtype=np.float32) + 0.5) / bw          # 화면 위치 (가까운 쪽 0 -> 먼 쪽 1)
    u = np.arcsin(np.clip(s, 0, 1)) / (np.pi / 2)              # 그 자리에 오는 팁 위치
    if far_left:
        s, u = s[::-1], u[::-1]
    mapx = np.tile((x0 + u * bw - 0.5).astype(np.float32), (h, 1))
    mapx = np.hstack([np.tile(np.arange(x0, dtype=np.float32), (h, 1)), mapx,
                      np.tile(np.arange(x1, w, dtype=np.float32), (h, 1))])
    mapy = np.tile(np.arange(h, dtype=np.float32)[:, None], (1, w))
    t2 = cv2.remap(np.ascontiguousarray(trgb), mapx, mapy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    a2 = cv2.remap(np.ascontiguousarray(a), mapx, mapy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    shade = np.ones(w, np.float32)
    shade[x0:x1] = 1.0 - TIP_SIDE_SHADE * s ** 2                # 먼 쪽(곡면이 꺾여 들어가는 쪽)일수록 어둡게
    return t2, a2, shade


TIP_KEEP_LENGTH = True     # 손톱 길이 = 팁의 길이:폭 비율대로 (뿌리 · 폭 · 방향은 레퍼런스 손톱 그대로, 끝만 늘이거나 줄여요)


                           #   팁이 더 길면 레퍼런스 손톱 밖(피부 · 배경)까지 붙이고, 더 짧으면 남는 옛 손톱은 지워요
TIP_LEN_RANGE = (0.6, 1.35)  # 길이를 레퍼런스 손톱의 이 배 안에서만 바꿔요 (더 길게 하면 옆에서 본 엄지 등이 허공에 떠요)

TIP_LEN_MIN_REF = 0.8      # 레퍼런스 손톱의 길이:폭이 이보다 작으면(옆이나 끝에서 본 손톱) 길이를 바꾸지 않아요


def tip_length_geo(g, t, W, H, rng=None):
    """레퍼런스 손톱 자리 g + 팁 사진 t -> 팁의 길이:폭 비율대로 끝(tip)을 옮긴 손톱 자리 (뿌리 · 폭 · 방향 그대로).
    붙였을 때 팁의 길이:폭 = 팁 사진의 길이:폭이 되게 해요. 바꿀 수 없으면 g 그대로."""
    import math
    _, tb = tip_alpha(t)
    if not tb:
        return g
    r_tip = (tb[3] - tb[1]) / max(1.0, tb[2] - tb[0])
    (tx, ty), (bx, by) = (g["tip"][0] * W, g["tip"][1] * H), (g["base"][0] * W, g["base"][1] * H)
    L = math.hypot(tx - bx, ty - by)
    if g.get("box"):
        P = box_px(g, W, H)
        w = float(math.hypot(*((P[0] + P[3]) / 2 - (P[1] + P[2]) / 2)))
    else:
        w = g["w"] * W
    if L < 4 or w < 2 or box_part(g) or L / w < TIP_LEN_MIN_REF:
        return g
    want = r_tip * w * TIP_PASTE_WIDEN / max(0.5, 1.0 - TIP_PASTE_BASE_INSET)
    rng = rng or TIP_LEN_RANGE
    k = min(rng[1], max(rng[0], want / L))
    if abs(k - 1.0) < 0.03:
        return g
    g2 = dict(g, tip=((bx + (tx - bx) * k) / W, (by + (ty - by) * k) / H), length_k=k)
    if g.get("box"):
        P = box_px(g, W, H)
        P[3] = P[0] + (P[3] - P[0]) * k
        P[2] = P[1] + (P[2] - P[1]) * k
        g2["box"] = dict(g["box"], corners=tuple((float(x / W), float(y / H)) for x, y in P))
    return g2


def _geo_px(g, W, H):
    """손톱 자리 -> (끝 점, 뿌리 점, 폭) 픽셀"""
    return (g["tip"][0] * W, g["tip"][1] * H), (g["base"][0] * W, g["base"][1] * H), g["w"] * W


def _read_lights(lsrc, geo, fingers, W, H):
    """빛은 원래 손톱에서 읽어요 -> {손가락: (명암, 반사광)}"""
    lights = {}
    if not TIP_RELIGHT:
        return lights
    for k in fingers:
        g = geo.get(k)
        if not g:
            continue
        try:
            lights[k] = nail_light(lsrc, _geo_px(g, W, H), k, outline=lambda gr, g=g: geo_outline(g, W, H, gr))
        except Exception as e:
            print(f"  ! 손톱 빛 읽기 실패 ({k}번): {type(e).__name__}: {e}")
    return lights


def _read_targets(lsrc, geo, fingers, W, H):
    """원래 손톱 모양 (레퍼런스에서 찾아요) - 팁을 이 모양 안에 자연스럽게 채워요"""
    targets = {}
    if not TIP_FIT_NAIL:
        return targets
    for k in fingers:
        g = geo.get(k)
        if not g:
            continue
        try:
            targets[k] = nail_ref_mask(lsrc, *_geo_px(g, W, H), outline=lambda gr, g=g: geo_outline(g, W, H, gr))
        except Exception as e:
            print(f"  ! 손톱 모양 찾기 실패 ({k}번): {type(e).__name__}: {e}")
    return targets


def _clear_nails(rgb0, geo, fingers, targets, W, H):
    """붙이기 전에 원래 손톱 자리를 둘레(피부 · 배경)로 메워요"""
    import cv2
    import numpy as np
    hole = np.zeros((H, W), np.uint8)
    for k in fingers:
        g = geo.get(k)
        if not g:
            continue
        cv2.fillPoly(hole, [np.int32(np.round(geo_outline(g, W, H, grow=1.12)))], 255)
        if k in targets:
            hole |= cv2.dilate(targets[k], np.ones((5, 5), np.uint8))
    if not hole.any():
        return rgb0
    r = max(3, int(0.004 * max(W, H)))
    return cv2.inpaint(rgb0, cv2.dilate(hole, np.ones((3, 3), np.uint8)), r, cv2.INPAINT_TELEA)


def _prep_tip(t, a, box, g, fit):
    """팁 사진 -> (팁 RGB float, 알파, 감은 팁 명암 또는 None)"""
    import cv2
    import numpy as np
    trgb = np.ascontiguousarray(np.asarray(t.convert("RGB")).copy())
    wrap_shade = None
    if TIP_SIDE_WRAP and box_part(g):      # 옆모습: 팁 전체를 둥글게 감아서 보이는 상자에만 붙여요
        trgb, a, wrap_shade = side_wrap(trgb, a, box, far_left=g["box"].get("hidden_side", 2) == 2)
    if fit:                           # 팁 바깥을 팁의 바탕색으로 이어 칠해요 -> 레퍼런스 손톱이 더 길거나 넓어도 자연스럽게
        outside = (a == 0).astype(np.uint8)
        if outside.any():
            trgb = cv2.inpaint(trgb, outside, max(5, trgb.shape[1] // 20), cv2.INPAINT_TELEA)
        a = np.full_like(a, 255)
    return trgb.astype(np.float32), a, wrap_shade


def _warp_box(trgb, a, box, g, W, H, fit, wrap_shade):
    """상자 = 팁 사진 네 귀퉁이를 상자 꼭짓점에 (원근 · 기울기 그대로) -> (rgb, 알파)"""
    import cv2
    import numpy as np
    x0, y0, x1, y1 = box
    # 일부만 보이는 손톱: 팁은 '손톱 전체' 상자에 붙이고, 보이는 상자 밖(돌아 들어간 쪽)은 잘라요
    Q = box_px(g, W, H, widen=TIP_PASTE_WIDEN, base_inset=TIP_PASTE_BASE_INSET,
               full=not (TIP_SIDE_WRAP and box_part(g)))
    M = cv2.getPerspectiveTransform(np.float32([[x1, y1], [x0, y1], [x0, y0], [x1, y0]]), np.float32(Q))
    rgb = cv2.warpPerspective(np.clip(trgb, 0, 255).astype(np.uint8), M, (W, H), flags=cv2.INTER_LANCZOS4,
                              borderMode=cv2.BORDER_REPLICATE)
    al = cv2.warpPerspective(a, M, (W, H), flags=cv2.INTER_LINEAR, borderValue=255 if fit else 0)
    if wrap_shade is not None:         # 감은 팁의 곡면 명암 (먼 쪽 어둡게)
        sh = cv2.warpPerspective(np.tile(wrap_shade, (a.shape[0], 1)), M, (W, H), flags=cv2.INTER_LINEAR,
                                 borderValue=1.0)
        rgb = np.clip(rgb.astype(np.float32) * sh[..., None], 0, 255).astype(np.uint8)
    elif box_part(g):
        vm = np.zeros((H, W), np.uint8)
        cv2.fillPoly(vm, [np.int32(np.round(box_px(g, W, H, widen=TIP_PASTE_WIDEN,
                                                   base_inset=TIP_PASTE_BASE_INSET)))], 255)
        vm = cv2.GaussianBlur(vm, (3, 3), 0)
        al = (al.astype(np.float32) * (vm.astype(np.float32) / 255.0)).astype(np.uint8)
    return rgb, al


def _warp_axis(trgb, a, box, g, W, H, fit):
    """상자가 없으면: 팁 사진 위 · 아래 가운데 -> 손톱 끝 · 뿌리, 오른쪽 -> 폭. 손톱이 너무 짧으면 None"""
    import cv2
    import numpy as np
    x0, y0, x1, y1 = box
    cx = (x0 + x1) / 2
    (tx, ty), (bx, by), _ = _geo_px(g, W, H)
    bx, by = bx + (tx - bx) * TIP_PASTE_BASE_INSET, by + (ty - by) * TIP_PASTE_BASE_INSET
    L = float(np.hypot(tx - bx, ty - by))
    if L < 4:
        return None
    ux, uy = (tx - bx) / L, (ty - by) / L          # 손톱 뿌리 -> 손톱 끝 방향
    rx, ry = -uy, ux                                 # 팁 사진의 오른쪽이 가는 방향 (뒤집지 않게)
    half = 0.5 * g["w"] * W * TIP_PASTE_WIDEN
    mx, my = (tx + bx) / 2, (ty + by) / 2
    src = np.float32([[cx, y0], [cx, y1], [x1, (y0 + y1) / 2]])
    dst = np.float32([[tx, ty], [bx, by], [mx + rx * half, my + ry * half]])
    M = cv2.getAffineTransform(src, dst)
    rgb = cv2.warpAffine(np.clip(trgb, 0, 255).astype(np.uint8), M, (W, H), flags=cv2.INTER_LANCZOS4,
                         borderMode=cv2.BORDER_REPLICATE)
    al = cv2.warpAffine(a, M, (W, H), flags=cv2.INTER_LINEAR, borderValue=255 if fit else 0)
    return rgb, al


def _too_short(g, W, H):
    import math
    (tx, ty), (bx, by), _ = _geo_px(g, W, H)
    return math.hypot(tx - bx, ty - by) * (1 - TIP_PASTE_BASE_INSET) < 4


def _paste_one(out, k, t, g, cx_):
    """팁 하나를 손톱 자리 g 에 붙여 out(float 사진)을 바꿔요"""
    import cv2
    import numpy as np
    W, H = cx_.W, cx_.H
    a, box = tip_alpha(t)
    if a is None:
        return out
    if TIP_KEEP_LENGTH:               # 손톱 길이 = 팁 비율대로 (옛 손톱은 위에서 이미 다 지웠어요)
        g = tip_length_geo(g, t, W, H, cx_.len_range)
    fit = k in cx_.targets and not TIP_KEEP_LENGTH
    trgb, a, wrap_shade = _prep_tip(t, a, box, g, fit)
    if _too_short(g, W, H):
        return out
    rgb, al = _warp_box(trgb, a, box, g, W, H, fit, wrap_shade) if g.get("box") else _warp_axis(trgb, a, box, g, W, H, fit)
    if fit:                           # 모양 = 레퍼런스의 원래 손톱 (가장자리는 1~2px 부드럽게)
        al = (al.astype(np.float32) / 255.0) * (cv2.GaussianBlur(cx_.targets[k], (0, 0), 1.2).astype(np.float32) / 255.0)
        al = al[..., None]
    else:
        al = cv2.GaussianBlur(al, (3, 3), 0).astype(np.float32)[..., None] / 255.0     # 가장자리만 살짝 부드럽게
    rgb = rgb.astype(np.float32)
    shade, spec = cx_.lights.get(k, (None, None))
    if shade is not None:             # 원래 손톱의 빛 방향 · 명암 · 반사광을 팁에 (색 · 무늬는 그대로, 밝기만)
        rgb = rgb * shade[..., None]
        rgb = rgb + (255.0 - rgb) * spec[..., None]
    if cx_.soft and k in cx_.soft:    # 모델이 다시 그릴 손가락(엄지): 팁을 흐리게 얹어 힌트만 줘요
        al = al * float(cx_.soft[k])
    return out * (1 - al) + rgb * al


def paste_tips(scene, geo, tips, fingers, light_src=None, len_range=None, soft=None):
    """레퍼런스 사진(scene) + 손톱 자리(geo {손가락 번호: {"tip", "base", "w"}}) + 팁 사진들 -> 팁을 붙인 사진.
    tips[i] 는 fingers[i] 번 손가락(1=엄지 ... 5=새끼)의 팁. 팁 픽셀은 돌리기 · 크기 맞추기만 해요 (색 그대로).
    붙이기 전에 원래 손톱 자리를 둘레(피부 · 배경)로 메워서, 팁이 덮지 못한 가장자리에 옛 손톱 색이 남지 않게 해요.
    soft: {손가락 번호: 진하기 0~1} - 모델이 다시 그릴 사진에서 그 손가락 팁을 흐리게 (힌트만). 예: 엄지"""
    from types import SimpleNamespace

    import numpy as np
    from PIL import Image
    rgb0 = np.ascontiguousarray(np.asarray(scene.convert("RGB")))
    H, W = rgb0.shape[:2]
    # 빛은 원래 손톱에서 읽어요 (light_src = 같은 크기의 원래 레퍼런스. 없으면 scene 자신 - 지우기 전에)
    lsrc = rgb0 if light_src is None else np.ascontiguousarray(np.asarray(light_src.convert("RGB").resize((W, H))))
    cx_ = SimpleNamespace(W=W, H=H, len_range=len_range, soft=soft, lights=_read_lights(lsrc, geo, fingers, W, H),
                          targets=_read_targets(lsrc, geo, fingers, W, H))
    out = _clear_nails(rgb0, geo, fingers, cx_.targets, W, H).astype(np.float32)
    for k, t in zip(fingers, tips):
        if geo.get(k):
            out = _paste_one(out, k, t, geo[k], cx_)
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))
