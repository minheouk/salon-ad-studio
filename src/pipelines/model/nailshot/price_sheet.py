"""가격표 그림."""
from nailshot.sheet import _price_font


def price_sheet(img, priced):
    """원본 팁 모음 사진 + [(세트 인식 결과, '5.0')] -> 세트마다 맨 오른쪽 팁의 오른쪽 아래에 가격 라벨을 넣은 사진.
    글자 크기는 팁 길이에 맞추고, 글자색은 그 자리 배경색을 어둡게(배경이 어두우면 밝게) 해서 사진 분위기에 맞춰요."""
    import numpy as np
    from PIL import ImageDraw
    out = img.convert("RGB").copy()
    W, H = out.size
    arr = np.asarray(out)
    d = ImageDraw.Draw(out)
    cl = lambda v: max(0.0, min(1.0, float(v)))
    for st, label in priced:
        ts = [t for t in st.get("tips", []) if "x" in t and "y" in t]
        if not ts or not label:
            continue
        L = max(0.02, min(0.5, float(st.get("tip_length") or 0.1))) * H
        pts = sorted(((cl(t["x"]) * W, cl(t["y"]) * H, t) for t in ts), key=lambda p: p[0])
        gaps = [pts[i + 1][0] - pts[i][0] for i in range(len(pts) - 1)]
        step = sorted(gaps)[len(gaps) // 2] if gaps else 0.45 * L
        x, y, t = pts[-1]
        ys = [y + 0.5 * L] + [cl(t[k]) * H for k in ("ey", "by") if k in t]
        bottom = max(ys)
        font = _price_font(max(12, int(round(0.12 * L))))
        l, tp, r, b = d.textbbox((0, 0), label, font=font)
        tw, th = r - l, b - tp
        lx = x + 0.55 * step
        lx = min(lx, W - tw - 0.01 * W)
        ty = min(bottom - th, H - th - 0.01 * H)
        # 그 자리 배경색 (라벨 둘레) -> 같은 색 계열로 어둡게 / 밝게
        x0, y0 = int(max(0, lx - 0.3 * tw)), int(max(0, ty - 0.5 * th))
        x1, y1 = int(min(W, lx + 1.3 * tw)), int(min(H, ty + 1.5 * th))
        bg = np.median(arr[y0:y1, x0:x1].reshape(-1, 3), axis=0) if x1 > x0 and y1 > y0 else np.array([200, 200, 200])
        lum = float(bg @ np.array([0.299, 0.587, 0.114]))
        col = bg * 0.55 if lum > 110 else bg + (255 - bg) * 0.65
        d.text((lx - l, ty - tp), label, font=font, fill=tuple(int(v) for v in col))
    return out
