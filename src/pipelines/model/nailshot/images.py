import base64
import io

from nailshot.config import OUTPUT_RATIO


def b64_jpeg(im, quality=90):
    buf = io.BytesIO()
    im.convert("RGB").save(buf, "JPEG", quality=quality)
    return base64.b64encode(buf.getvalue()).decode()


def _label_font(size, korean=False):
    from PIL import ImageFont
    for f in (("C:/Windows/Fonts/malgunbd.ttf", "C:/Windows/Fonts/malgun.ttf") if korean else ()) +              ("C:/Windows/Fonts/arialbd.ttf", "DejaVuSans-Bold.ttf"):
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
    import cv2, numpy as np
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
