"""이미지 공통 도우미 (크기 · 비율 · 인코딩)."""
import base64
import io

from nailshot.config import OUTPUT_RATIO

HIDE_TIP_GREY = (196, 196, 196)   # 장면에 없는 손가락 팁을 덮는 회색 팁 모양 (안 · 테두리)
HIDE_TIP_LINE = (160, 160, 160)
CLEAN_SET_PHOTO = True   # 이미지 모델에 보내는 '원본 세트 사진'에서 이 세트의 팁 5개 둘레만 남기고 나머지(옆 세트 팁 · 글자)는 지워요


def clean_set_photo(img, hints, hide=()):
    """세트 사진 + 세트 hints(팁마다 끝 · 뿌리 · 폭, 이 사진 기준 px) -> 팁 둘레만 남기고 나머지를 밝은 회색으로 지운 사진
    (팁들 둘레로 잘라요). 옆 세트의 팁이 사진 가장자리에 걸려 있어도 이미지 모델이 그걸 1번 팁으로 세지 않게. 못 하면 그대로.
    hide = 회색 팁 모양으로 덮을 팁 번호 (1 = 왼쪽 첫 팁 = 엄지). 장면에 없는 손가락의 디자인을 장면 모델이 다른 손가락에
    옮기지 않게 해요. 자리(팁 개수)는 그대로 남아 '왼쪽에서 n번째 팁' 세기는 바뀌지 않아요."""
    import math

    import cv2
    import numpy as np
    from PIL import Image
    h = hints or {}
    ends, bases, wids = h.get("ends") or [], h.get("bases") or [], h.get("wids") or []
    if not CLEAN_SET_PHOTO or len(ends) < 2 or len(ends) != len(bases):
        return img
    W, H = img.size
    m = np.zeros((H, W), np.uint8)
    lens = [math.hypot(e[0] - b[0], e[1] - b[1]) for e, b in zip(ends, bases) if e and b]
    if not lens:
        return img
    L = sorted(lens)[len(lens) // 2]
    for k, (e, b) in enumerate(zip(ends, bases)):
        if not e or not b:
            continue
        ln = max(math.hypot(e[0] - b[0], e[1] - b[1]), 0.5 * L)
        wd = float(wids[k]) if k < len(wids) and wids[k] else 0.6 * ln
        ang = math.degrees(math.atan2(e[0] - b[0], -(e[1] - b[1])))
        rect = (((e[0] + b[0]) / 2, (e[1] + b[1]) / 2), (wd * 1.5, ln * 1.18), ang)   # 장식이 튀어나와도 들어가게
        cv2.fillPoly(m, [np.int32(np.round(cv2.boxPoints(rect)))], 255)
    if m.sum() < 0.05 * 255 * W * H:
        return img
    soft = cv2.GaussianBlur(m, (0, 0), max(2.0, W / 300.0))
    out = Image.composite(img.convert("RGB"), Image.new("RGB", (W, H), (240, 240, 240)), Image.fromarray(soft))
    out = _grey_tips(out, ends, bases, wids, L, hide)
    ys, xs = np.nonzero(m)
    pad = int(0.06 * L)
    return out.crop((max(0, xs.min() - pad), max(0, ys.min() - pad), min(W, xs.max() + pad + 1), min(H, ys.max() + pad + 1)))


def _grey_tips(img, ends, bases, wids, L, hide):
    """세트 사진의 팁 hide(번호 1~)를 같은 자리 · 크기의 회색 팁 모양으로 덮어요 (장식이 튀어나온 부분까지)."""
    import math

    import cv2
    import numpy as np
    from PIL import Image
    idx = [k - 1 for k in hide or () if 0 < k <= len(ends) and ends[k - 1] and bases[k - 1]]
    if not idx:
        return img
    a = np.array(img.convert("RGB"))
    for i in idx:
        e, b = ends[i], bases[i]
        ln = max(math.hypot(e[0] - b[0], e[1] - b[1]), 0.5 * L)
        wd = float(wids[i]) if i < len(wids) and wids[i] else 0.6 * ln
        ang = math.degrees(math.atan2(e[0] - b[0], -(e[1] - b[1])))
        c = (int(round((e[0] + b[0]) / 2)), int(round((e[1] + b[1]) / 2)))
        ax = (max(2, int(wd * 0.62)), max(2, int(ln * 0.58)))
        cv2.ellipse(a, c, ax, ang, 0, 360, HIDE_TIP_GREY, -1, cv2.LINE_AA)
        cv2.ellipse(a, c, ax, ang, 0, 360, HIDE_TIP_LINE, max(1, int(round(L / 60))), cv2.LINE_AA)
    return Image.fromarray(a)


def b64_jpeg(im, quality=90):
    buf = io.BytesIO()
    im.convert("RGB").save(buf, "JPEG", quality=quality)
    return base64.b64encode(buf.getvalue()).decode()


def frame_ratio(img, keep, rw=None, rh=None):
    """rw:rh 비율로 맞춰요. keep(사진 비율 점들 - 손톱 끝 · 뿌리)이 모두 들어가게 잘라 보고,
    안 되면 자르지 않고 흐린 배경으로 넓혀요 (손톱이 잘리지 않게)."""
    from PIL import Image, ImageFilter
    rw, rh = rw or OUTPUT_RATIO[0], rh or OUTPUT_RATIO[1]
    W, H = img.size
    if W * rh == H * rw:
        return img
    xs = [p[0] * W for p in keep] or [W / 2]
    ys = [p[1] * H for p in keep] or [H / 2]
    pad = 0.04 * max(W, H)
    if W * rh > H * rw:                                  # 넓음 -> 양옆 자르기
        nw = round(H * rw / rh)
        lo, hi = max(xs) + pad - nw, min(xs) - pad       # 자르는 왼쪽 끝이 될 수 있는 범위
        if lo <= hi:
            x = int(min(max((lo + hi) / 2, 0), W - nw))
            if x <= min(xs) - pad + 1 and x + nw >= max(xs) + pad - 1:
                return img.crop((x, 0, x + nw, H))
        nw2, nh2 = W, round(W * rh / rw)
    else:                                                # 좁음 -> 위아래 자르기
        nh = round(W * rh / rw)
        lo, hi = max(ys) + pad - nh, min(ys) - pad
        if lo <= hi:
            y = int(min(max((lo + hi) / 2, 0), H - nh))
            if y <= min(ys) - pad + 1 and y + nh >= max(ys) + pad - 1:
                return img.crop((0, y, W, y + nh))
        nw2, nh2 = round(H * rw / rh), H
    # 자르면 손톱이 잘려요 -> 같은 사진을 크게 흐려서 바탕으로 깔고 가운데에 원본을 그대로
    bg = img.resize((max(nw2, W), max(nh2, H)), Image.LANCZOS).filter(ImageFilter.GaussianBlur(max(W, H) // 25))
    cw, ch = max(nw2, W), max(nh2, H)
    bg = bg.crop(((bg.width - cw) // 2, (bg.height - ch) // 2, (bg.width - cw) // 2 + cw, (bg.height - ch) // 2 + ch))
    bg.paste(img, ((cw - W) // 2, (ch - H) // 2))
    return bg


def _label_font(size, korean=False):
    from PIL import ImageFont
    fonts = ("C:/Windows/Fonts/malgunbd.ttf", "C:/Windows/Fonts/malgun.ttf") if korean else ()
    for f in fonts + ("C:/Windows/Fonts/arialbd.ttf", "DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(f, size)
        except Exception:
            pass
    try:
        return ImageFont.load_default(size=size)
    except Exception:
        return ImageFont.load_default()


def canvas_size(w, h):
    """API 가 받는 크기 중 손 사진 비율에 가장 가까운 것."""
    r = w / h
    return min([(1024, 1024), (1024, 1536), (1536, 1024)], key=lambda s: abs(s[0] / s[1] - r))


def pad_to_ratio(img, rw, rh):
    """가장자리 색을 늘여 rw:rh 비율로 넓혀요 (자르지 않으니 손이 잘리지 않아요). -> (사진, 넓혔는지)"""
    import cv2
    import numpy as np
    from PIL import Image
    W, H = img.size
    if abs(W * rh - H * rw) <= max(W, H) // 100:
        return img, False
    if W * rh > H * rw:                       # 너무 넓음 -> 위아래를 넓혀요
        add = round(W * rh / rw) - H; t, b, l, r = add // 2, add - add // 2, 0, 0
    else:                                     # 너무 좁음 -> 양옆을 넓혀요
        add = round(H * rw / rh) - W; t, b, l, r = 0, 0, add // 2, add - add // 2
    a = cv2.copyMakeBorder(np.asarray(img.convert("RGB")), t, b, l, r, cv2.BORDER_REPLICATE)
    return Image.fromarray(a), True


def crop_to_ratio(img, rw=OUTPUT_RATIO[0], rh=OUTPUT_RATIO[1]):
    """가운데를 기준으로 rw:rh 비율로 잘라요 (이미 그 비율이면 그대로)."""
    W, H = img.size
    if W * rh == H * rw:
        return img
    if W * rh > H * rw:
        nw = round(H * rw / rh); x = (W - nw) // 2
        return img.crop((x, 0, x + nw, H))
    nh = round(W * rh / rw); y = (H - nh) // 2
    return img.crop((0, y, W, y + nh))


def png_bytes(img):
    buf = io.BytesIO(); img.save(buf, "PNG"); return buf.getvalue()
