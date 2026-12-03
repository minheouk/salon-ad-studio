"""가격표: 세트마다 가격 배정 (순서 · 왼쪽/오른쪽 · 행 · 열 규칙) + 원본 팁 모음 사진에 매장명 · 가격 배지 그리기."""
from PIL import ImageDraw, ImageFont

from nailshot.sheet import _price_font, sets_reading_order

# 규칙이 겹치면 더 구체적인 규칙이 이겨요 (all < 왼쪽/오른쪽/위/아래 < 모서리 · 행 · 열 < 세트 번호)
SPECIFICITY = {"all": 0, "left": 1, "right": 1, "top": 1, "bottom": 1,
               "top_left": 2, "top_right": 2, "bottom_left": 2, "bottom_right": 2,
               "row_number": 2, "column_number": 2, "set_number": 3}
SAME_COLUMN = 0.08          # 세트 가운데 x 가 이만큼(사진 폭 비율) 안이면 같은 열


# ---------------------------------------------------------------------------------------------- 가격 배정
def _tips(st):
    return [t for t in st.get("tips", []) if "x" in t and "y" in t]


def _set_center(st):
    """세트 -> (가운데 x, 가운데 y, 팁 길이). 0~1 비율."""
    tips = _tips(st)
    if not tips:
        return 0.5, 0.5, 0.1
    return (sum(float(t["x"]) for t in tips) / len(tips), sum(float(t["y"]) for t in tips) / len(tips),
            max(0.02, float(st.get("tip_length") or 0.1)))


def _rows(xy):
    """세트 가운데들 -> (줄 수, {세트 번호: 줄 번호}). 위 줄부터 0."""
    rows, row_of = [], {}
    for i in sorted(range(len(xy)), key=lambda j: xy[j][1]):
        _x, y, length = xy[i]
        if rows and abs(y - rows[-1][0]) < 0.6 * max(length, rows[-1][2]):
            members = rows[-1][1]
            members.append(i)
            rows[-1][0] = sum(xy[j][1] for j in members) / len(members)
            rows[-1][2] = max(xy[j][2] for j in members)
        else:
            rows.append([y, [i], length])
        row_of[i] = len(rows) - 1
    return len(rows), row_of


def _split_x(xy, by_x):
    """왼쪽/오른쪽을 나누는 x. 가장 넓은 틈이 보통 틈보다 확실히 넓으면 그 가운데, 아니면 사진 가운데."""
    gaps = [(xy[b][0] - xy[a][0], a, b) for a, b in zip(by_x, by_x[1:])]
    if not gaps:
        return 0.5
    typical = sorted(g[0] for g in gaps)[len(gaps) // 2]
    widest, left, right = max(gaps)
    if widest > max(0.08, typical * 1.8):
        return (xy[left][0] + xy[right][0]) / 2
    return 0.5


def _columns(xy, by_x):
    """{세트 번호: 열 번호}. 왼쪽 열부터 0."""
    groups, col_of = [], {}
    for i in by_x:
        if groups and xy[i][0] - sum(xy[j][0] for j in groups[-1]) / len(groups[-1]) < SAME_COLUMN:
            groups[-1].append(i)
        else:
            groups.append([i])
        col_of[i] = len(groups) - 1
    return col_of


def set_positions(ordered):
    """읽는 순서의 세트들 -> 세트마다 {index, row, col (1부터), left, top, bottom}."""
    xy = [_set_center(st) for st in ordered]
    n_rows, row_of = _rows(xy)
    by_x = sorted(range(len(xy)), key=lambda j: xy[j][0])
    split_x = _split_x(xy, by_x)
    col_of = _columns(xy, by_x)
    return [{"index": i + 1, "row": row_of[i] + 1, "col": col_of[i] + 1, "left": xy[i][0] <= split_x,
             "top": row_of[i] == 0, "bottom": row_of[i] == n_rows - 1} for i in range(len(xy))]


def _matches(selector, number, p):
    left, top, bottom = p["left"], p["top"], p["bottom"]
    checks = {"all": True, "left": left, "right": not left, "top": top, "bottom": bottom,
              "top_left": top and left, "top_right": top and not left,
              "bottom_left": bottom and left, "bottom_right": bottom and not left,
              "set_number": p["index"] == number, "row_number": p["row"] == number,
              "column_number": p["col"] == number}
    return checks.get(selector, False)


def _rule_number(rule):
    try:
        return int(rule.get("number") or 0)
    except (TypeError, ValueError):
        return 0


def _apply_rule(rule, positions, assigned, best):
    selector = str(rule.get("selector") or "")
    spec = SPECIFICITY.get(selector)
    if spec is None:
        return
    price, number = str(rule.get("price") or "").strip(), _rule_number(rule)
    for i, p in enumerate(positions):
        if _matches(selector, number, p) and spec >= best[i]:
            assigned[i], best[i] = price, spec


def _base_prices(n, prices, repeat_price_for_all):
    prices = list(prices or [])
    if repeat_price_for_all and prices:
        return [prices[0]] * n
    return prices[:n] + [None] * max(0, n - len(prices))


def assign_set_prices(sets, prices, rules=None, repeat_price_for_all=False):
    """가격 목록과 왼쪽/오른쪽·행·열 규칙을 인식 순서의 세트들에 배정해요 -> (읽는 순서의 세트, 세트마다 가격)."""
    ordered = sets_reading_order(sets)
    assigned = _base_prices(len(ordered), prices, repeat_price_for_all)
    if not rules or not ordered:
        return ordered, assigned
    positions = set_positions(ordered)
    best = [-1] * len(ordered)
    for rule in rules:
        _apply_rule(rule, positions, assigned, best)
    return ordered, assigned


# ---------------------------------------------------------------------------------------------- 가격표 그리기
def _brand_font(size):
    for f in ("C:/Windows/Fonts/batang.ttc", "C:/Windows/Fonts/batang.ttf", "C:/Windows/Fonts/Gungsuh.ttc",
              "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc",
              "/usr/share/fonts/truetype/noto/NotoSerifCJK-Regular.ttc",
              "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
              "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
              "/usr/share/fonts/truetype/nanum/NanumMyeongjo.ttf",
              "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
              "C:/Windows/Fonts/Georgia.ttf", "C:/Windows/Fonts/georgia.ttf", "C:/Windows/Fonts/Times.ttf",
              "C:/Windows/Fonts/malgun.ttf", "DejaVuSerif.ttf"):
        try:
            return ImageFont.truetype(f, size)
        except Exception:
            pass
    return ImageFont.load_default()


def _layout_split_x(sets):
    """세트가 2열(열마다 2세트 이상)이면 두 열 사이 x, 아니면 None. 왼쪽 열은 배지를 왼쪽에 붙여요."""
    columns = []
    for st in sets:
        tips = _tips(st)
        if not tips:
            continue
        cx = sum(float(t["x"]) for t in tips) / len(tips)
        group = next((g for g in columns if abs(cx - g["x"] / g["n"]) < SAME_COLUMN), None)
        if group is None:
            columns.append({"x": cx, "n": 1})
        else:
            group["x"] += cx
            group["n"] += 1
    columns.sort(key=lambda g: g["x"] / g["n"])
    if len(columns) == 2 and min(g["n"] for g in columns) >= 2:
        return (columns[0]["x"] / columns[0]["n"] + columns[1]["x"] / columns[1]["n"]) / 2
    return None


def _measure(d, labels, font):
    out = {}
    for text in labels:
        left, top, right, bottom = d.textbbox((0, 0), text, font=font, stroke_width=1)
        out[text] = (left, top, right - left, bottom - top)
    return out


def _pads(font_size):
    return max(6, int(font_size * 0.21)), max(4, int(font_size * 0.12))


def _fit_badge(d, labels, W, H):
    """모든 배지를 같은 크기로: 가장 긴 가격이 사진 폭의 18% 안에 들 때까지 글자를 줄여요."""
    size = max(13, int(round(min(W, H) * 0.030)))
    font = _price_font(size)
    metrics, (padx, pady) = _measure(d, labels, font), _pads(size)
    while metrics and max(v[2] for v in metrics.values()) + 2 * padx > W * 0.18 and size > 11:
        size -= 2
        font = _price_font(size)
        metrics, (padx, pady) = _measure(d, labels, font), _pads(size)
    return {"font": font, "size": size, "metrics": metrics,
            "w": max((v[2] for v in metrics.values()), default=0) + 2 * padx,
            "h": max((v[3] for v in metrics.values()), default=0) + 2 * pady}


def _draw_brand(d, brand, W, H):
    title = str(brand).strip()[:50]
    size = max(18, int(min(W, H) * 0.055))
    font = _brand_font(size)
    box = d.textbbox((0, 0), title, font=font)
    while box[2] - box[0] > W * 0.82 and size > 14:
        size -= 2
        font = _brand_font(size)
        box = d.textbbox((0, 0), title, font=font)
    tw, th = box[2] - box[0], box[3] - box[1]
    d.text(((W - tw) / 2 - box[0], max(int(H * 0.025), int(H * 0.075) - th / 2) - box[1]), title,
           font=font, fill=(48, 43, 47), stroke_width=max(1, H // 1600), stroke_fill=(248, 246, 242))


def _tip_extent(ts, W, H):
    """팁 가운데 · 끝 · 뿌리 점 -> 픽셀 x 목록, y 목록"""
    def cl(v):
        return max(0.0, min(1.0, float(v)))
    xs, ys = [], []
    for tip in ts:
        for xk, yk in (("x", "y"), ("ex", "ey"), ("bx", "by")):
            if xk in tip and yk in tip:
                xs.append(cl(tip[xk]) * W)
                ys.append(cl(tip[yk]) * H)
    return xs, ys


def _badge_xy(st, ts, W, H, badge, split_x):
    """배지 자리: 세트 오른쪽 아래 (2열의 왼쪽 열이면 왼쪽 아래). 팁은 가리지 않아요."""
    half = 0.22 * max(0.02, min(0.5, float(st.get("tip_length") or 0.1))) * H
    xs, ys = _tip_extent(ts, W, H)
    left, right = max(4, min(xs) - half), min(W - 4, max(xs) + half)
    bottom = min(H - 4, max(ys) + half)
    gap = max(6, int(badge["size"] * 0.35))
    center_x = sum(float(t["x"]) for t in ts) / len(ts)
    put_left = split_x is not None and center_x < split_x
    desired_x = left - badge["w"] - gap if put_left else right + gap
    return (int(max(4, min(W - badge["w"] - 4, desired_x))),
            int(max(4, min(H - badge["h"] - 4, bottom - badge["h"] + gap))))


def _draw_badge(d, text, bx, by, badge):
    left, top, tw, th = badge["metrics"][text]
    size, bw, bh = badge["size"], badge["w"], badge["h"]
    d.rounded_rectangle((bx, by, bx + bw, by + bh), radius=max(7, int(size * 0.24)),
                        fill=(48, 37, 49), outline=(255, 250, 242), width=max(2, size // 18))
    d.text((bx + (bw - tw) / 2 - left, by + (bh - th) / 2 - top), text, font=badge["font"],
           fill=(255, 255, 255), stroke_width=1, stroke_fill=(35, 27, 36))


def price_sheet(img, priced, brand="", layout_sets=None):
    """원본 사진 안에 매장명과 균일한 가격 배지를 표시하고 네일 팁은 가리지 않아요.
    priced = [(세트 인식 결과, '5.0')], layout_sets = 2열 판단에 쓸 세트 전체 (없으면 priced 의 세트)."""
    out = img.convert("RGB").copy()
    W, H = out.size
    d = ImageDraw.Draw(out)
    labels = [str(label).strip() for _st, label in priced if str(label).strip()]
    split_x = _layout_split_x(layout_sets or [item[0] for item in priced])
    badge = _fit_badge(d, labels, W, H)
    if brand:
        _draw_brand(d, brand, W, H)
    for st, label in priced:
        ts = _tips(st)
        text = str(label).strip() if label else ""
        if not ts or text not in badge["metrics"]:
            continue
        bx, by = _badge_xy(st, ts, W, H, badge, split_x)
        _draw_badge(d, text, bx, by, badge)
    return out
