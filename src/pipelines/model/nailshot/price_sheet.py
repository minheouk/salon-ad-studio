"""가격표: 세트마다 가격 배정 (순서 · 왼쪽/오른쪽 · 행 · 열 규칙) + 원본 팁 모음 사진에 매장명 · 가격 배지 그리기."""
import math

from PIL import Image, ImageDraw, ImageFont, ImageStat

from nailshot.sheet import _price_font, sets_reading_order

# 규칙이 겹치면 더 구체적인 규칙이 이겨요 (all < 왼쪽/오른쪽/위/아래 < 모서리 · 행 · 열 < 세트 번호)
SPECIFICITY = {"all": 0, "left": 1, "right": 1, "top": 1, "bottom": 1,
               "top_left": 2, "top_right": 2, "bottom_left": 2, "bottom_right": 2,
               "row_number": 2, "column_number": 2, "set_number": 3}
SAME_COLUMN = 0.08          # 세트 가운데 x 가 이만큼(사진 폭 비율) 안이면 같은 열


# ---------------------------------------------------------------------------------------------- 가격 배정
def _tips(st):
    tips = st.get("tips", []) if isinstance(st, dict) else []
    valid = []
    for tip in tips if isinstance(tips, (list, tuple)) else []:
        if not isinstance(tip, dict) or "x" not in tip or "y" not in tip:
            continue
        try:
            x, y = float(tip["x"]), float(tip["y"])
        except (TypeError, ValueError):
            continue
        if math.isfinite(x) and math.isfinite(y) and 0 <= x <= 1 and 0 <= y <= 1:
            valid.append(tip)
    return valid


def _tip_length(st):
    """팁 길이 비율을 읽고 누락·잘못된 값·무한대는 안전한 기본값으로 바꿔요."""
    try:
        length = float(st.get("tip_length") or 0.1)
    except (AttributeError, TypeError, ValueError):
        length = 0.1
    if not math.isfinite(length):
        length = 0.1
    return max(0.02, min(1.0, length))


def _set_center(st):
    """세트 -> (가운데 x, 가운데 y, 팁 길이). 0~1 비율."""
    tips = _tips(st)
    if not tips:
        return 0.5, 0.5, 0.1
    return (sum(float(t["x"]) for t in tips) / len(tips), sum(float(t["y"]) for t in tips) / len(tips),
            _tip_length(st))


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
    """세트가 2열이면 두 열 사이 x, 아니면 None. 왼쪽 열은 배지를 왼쪽에 붙여요.
    한 줄에 세트 2개만 나란히 있는 사진(열마다 1세트)도 2열이에요 - 예전에는 '열마다 2세트 이상'만 2열로 봐서
    왼쪽 세트 배지가 두 세트 사이(오른쪽 세트의 첫 팁 위)에 붙었어요."""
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
    if len(columns) == 2:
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
        try:
            value = float(v)
        except (TypeError, ValueError):
            return None
        return max(0.0, min(1.0, value)) if math.isfinite(value) else None
    xs, ys = [], []
    for tip in ts:
        for xk, yk in (("x", "y"), ("ex", "ey"), ("bx", "by")):
            if xk in tip and yk in tip:
                x, y = cl(tip[xk]), cl(tip[yk])
                if x is not None and y is not None:
                    xs.append(x * W)
                    ys.append(y * H)
    return xs, ys


# 배지 자리는 세트마다 따로 정하지 않고 '줄'과 '열' 단위로 맞춰요.
#   luna 좌표는 세트마다 오차가 달라서, 세트마다 따로 붙이면 배지가 들쭉날쭉하고 옆 줄을 침범했어요.
#   - 같은 줄(세트 가운데 y 가 비슷한 세트들, 왼쪽 열 · 오른쪽 열 모두): 배지 세로 가운데 = 그 줄 팁 중심선 평균
#     (팁 중심은 luna 좌표 중 가장 안정적이에요. 손톱 끝 · 뿌리 점과 tip_length 는 오차가 커요)
#   - 같은 열(세트 가운데 x 가 비슷한 세트들): 배지 x = 그 열 세트들 중 가장 바깥 끝 바로 옆 (세로로 일직선)
ROW_SAME = 0.6              # 세트 가운데 y 차이가 팁 길이의 이 배 안이면 같은 줄
EDGE = 4                    # 배지와 사진 가장자리 사이 최소 여백 (px)


def _set_geom(st, W, H):
    """세트 -> 픽셀 기준 {cx, cy, left, right, L}. 팁 점이 없으면 None."""
    ts = _tips(st)
    if not ts:
        return None
    # tip_length 는 이미지 높이에 대한 비율이다. 0.5로 제한하면 긴 팁의 경계가 실제보다
    # 안쪽으로 잡힐 수 있으므로, 비정상 값만 0.02~1.0 범위로 제한한다.
    L = _tip_length(st) * H
    xs, _ys = _tip_extent(ts, W, H)
    widths = []
    for tip in ts:
        try:
            width_ratio = float(tip.get("w") or 0)
        except (AttributeError, TypeError, ValueError):
            continue
        if math.isfinite(width_ratio) and 0 < width_ratio <= 1:
            widths.append(width_ratio * W / 2)
    half = max(0.22 * L, max(widths, default=0)) + max(EDGE, 4)
    return {"cx": sum(float(t["x"]) for t in ts) / len(ts) * W, "cy": sum(float(t["y"]) for t in ts) / len(ts) * H,
            "left": min(xs) - half, "right": max(xs) + half, "L": L}


def _group(geoms, key, same):
    """geoms 를 key 순서로 늘어놓고, 무리 평균과 가까우면(same(무리, g)) 같은 무리 -> 무리 목록 [[g, ...]]."""
    groups = []
    for g in sorted(geoms, key=lambda v: v[key]):
        if groups and same(groups[-1], g):
            groups[-1].append(g)
        else:
            groups.append([g])
    return groups


def _mean(gs, key):
    return sum(g[key] for g in gs) / len(gs)


def _same_row(gs, g):
    return abs(g["cy"] - _mean(gs, "cy")) < ROW_SAME * max(g["L"], max(v["L"] for v in gs))


def _same_col(W):
    return lambda gs, g: abs(g["cx"] - _mean(gs, "cx")) < SAME_COLUMN * W


def _unique_sets(priced, layout_sets):
    """가격 붙은 세트 + 배치 계산용 전체 세트 (같은 객체는 한 번만)"""
    seen, out = set(), []
    for st in [s for s, _ in priced] + list(layout_sets or []):
        if id(st) not in seen:
            seen.add(id(st))
            out.append(st)
    return out


def _col_side(col, prev_right, next_left, need, prefer_left):
    """열 하나 -> 배지를 왼쪽에 붙일지. 원하는 쪽(2열의 왼쪽 열 = 왼쪽, 그 밖 = 오른쪽)에 자리가 없고
    반대쪽에 있으면 반대쪽으로. 양쪽 다 없으면 원하는 쪽 (바깥 열이면 price_sheet 가 사진 옆을 넓혀요)."""
    room_l = min(g["left"] for g in col) - prev_right
    room_r = next_left - max(g["right"] for g in col)
    fits_pref = (room_l if prefer_left else room_r) >= need
    fits_other = (room_r if prefer_left else room_l) >= need
    return prefer_left if fits_pref or not fits_other else not prefer_left


def _column_x(cols, W, badge, gap, split_x):
    """열마다 배지 x (사진 밖이면 음수 또는 W 넘음 -> price_sheet 가 그만큼 사진 옆을 넓혀요)."""
    need = badge["w"] + 2 * gap
    xs = []
    for c, col in enumerate(cols):
        prev_right = max(g["right"] for g in cols[c - 1]) if c else 0
        next_left = min(g["left"] for g in cols[c + 1]) if c + 1 < len(cols) else W
        prefer_left = split_x is not None and _mean(col, "cx") < split_x * W
        if _col_side(col, prev_right, next_left, need, prefer_left):
            xs.append(min(g["left"] for g in col) - badge["w"] - gap)
        else:
            xs.append(max(g["right"] for g in col) + gap)
    return xs


def _badge_layout(all_sets, W, H, badge, split_x):
    """전체 세트 -> ({id(세트): [배지 x, 배지 y, 줄 번호, 열 번호]}, (왼쪽으로 나간 px, 오른쪽으로 나간 px)).
    줄마다 y 하나, 열마다 x 하나. 배지가 사진 밖으로 나가면 사진 안으로 밀어 넣지 않고(팁을 덮어요) 나간 양을 돌려줘요
    -> _fit_badges 가 사진을 그만큼 줄여 같은 크기 안에 여백을 만들어요."""
    geoms = []
    for st in all_sets:
        g = _set_geom(st, W, H)
        if g:
            g["id"] = id(st)
            geoms.append(g)
    gap = max(6, int(badge["size"] * 0.35))
    cols = _group(geoms, "cx", _same_col(W))
    xs = _column_x(cols, W, badge, gap, split_x)
    pad_l = max(0, int(round(EDGE - min(xs, default=EDGE))))
    pad_r = max(0, int(round(max((x + badge["w"] for x in xs), default=0) - (W - EDGE))))
    out = {}
    for c, (col, x) in enumerate(zip(cols, xs)):
        for g in col:
            out[g["id"]] = [int(round(x)), 0, 0, c]
    for r, row in enumerate(_group(geoms, "cy", _same_row)):
        y = _mean(row, "cy") - badge["h"] / 2
        for g in row:
            out[g["id"]][1:3] = [int(max(EDGE, min(H - badge["h"] - EDGE, y))), r]
    return out, (pad_l, pad_r)


FIT_MIN_SCALE = 0.6         # 배지 자리를 만들려고 사진을 줄이는 하한 (이보다 더 줄여야 하면 배지를 사진 안쪽 끝에 붙여요)
X_KEYS, Y_KEYS = ("x", "ex", "bx"), ("y", "ey", "by")


def _moved_set(st, f, ox, oy, W, H):
    """세트 좌표(0~1)를 '사진을 f 배로 줄여 (ox, oy) 에 놓은 같은 크기 캔버스' 기준으로 옮겨요."""
    tips = []
    for t in st.get("tips", []):
        t2 = dict(t)
        for k in X_KEYS:
            if k in t:
                t2[k] = (ox + float(t[k]) * W * f) / W
        for k in Y_KEYS:
            if k in t:
                t2[k] = (oy + float(t[k]) * H * f) / H
        tips.append(t2)
    return dict(st, tips=tips, tip_length=float(st.get("tip_length") or 0.1) * f)


def _background(img):
    """사진 테두리 색 (가운데 값) - 줄인 사진 둘레 여백을 이 색으로 채워요"""
    W, H = img.size
    k = max(1, min(W, H) // 50)
    strips = [img.crop(b) for b in ((0, 0, W, k), (0, H - k, W, H), (0, 0, k, H), (W - k, 0, W, H))]
    vals = [ImageStat.Stat(c).median for c in strips]
    return tuple(int(sorted(v[i] for v in vals)[len(vals) // 2]) for i in range(3))


def _fit_badges(img, sets, badge, split_x):
    """배지가 들어갈 자리가 없으면(팁이 사진 끝까지 참) 사진을 조금 줄여 같은 크기 캔버스 안에 여백을 만들어요.
    -> (캔버스(원본과 같은 크기), {id(원래 세트): [배지 x, y, 줄, 열]}). 배지 크기는 그대로예요."""
    W, H = img.size
    spots, (pl, pr) = _badge_layout(sets, W, H, badge, split_x)
    if not pl and not pr:
        return img, {id(st): spots[id(st)] for st in sets if id(st) in spots}
    need_l = need_r = 0.0
    for _ in range(8):                 # 줄이면 팁도 안쪽으로 들어와서 몇 번 만에 딱 맞아요
        need_l, need_r = need_l + pl, need_r + pr
        f = max(FIT_MIN_SCALE, (W - need_l - need_r) / W)
        ox = (W - W * f) * need_l / max(1e-6, need_l + need_r)
        oy = (H - H * f) / 2
        moved = [_moved_set(st, f, ox, oy, W, H) for st in sets]
        spots, (pl, pr) = _badge_layout(moved, W, H, badge, split_x)
        if (not pl and not pr) or f <= FIT_MIN_SCALE:
            break
    canvas = Image.new("RGB", (W, H), _background(img))
    canvas.paste(img.resize((max(1, round(W * f)), max(1, round(H * f))), Image.LANCZOS), (round(ox), round(oy)))
    print(f"  가격표: 팁이 사진 끝까지 차서 사진을 {f * 100:.0f}% 로 줄여 배지 자리를 만들었어요 (가격표 크기는 그대로)")
    out = {}
    for st, mv in zip(sets, moved):
        if id(mv) in spots:
            x = spots[id(mv)][0]
            out[id(st)] = [int(max(EDGE, min(W - badge["w"] - EDGE, x)))] + spots[id(mv)][1:]
    return canvas, out


def _draw_badge(d, text, bx, by, badge):
    left, top, tw, th = badge["metrics"][text]
    size, bw, bh = badge["size"], badge["w"], badge["h"]
    d.rounded_rectangle((bx, by, bx + bw, by + bh), radius=max(7, int(size * 0.24)),
                        fill=(48, 37, 49), outline=(255, 250, 242), width=max(2, size // 18))
    d.text((bx + (bw - tw) / 2 - left, by + (bh - th) / 2 - top), text, font=badge["font"],
           fill=(255, 255, 255), stroke_width=1, stroke_fill=(35, 27, 36))


def price_sheet(img, priced, brand="", layout_sets=None):
    """원본 사진에 매장명과 균일한 가격 배지를 표시하고 네일 팁은 가리지 않아요.
    가격표 크기는 항상 원본과 같아요: 팁이 사진 좌우 끝까지 차서 배지 자리가 없으면, 사진을 필요한 만큼만 줄여
    같은 크기 안에 여백(사진 테두리 색)을 만들고 그 여백에 배지를 붙여요.
    priced = [(세트 인식 결과, "5.0")], layout_sets = 2열 판단 · 줄/열 맞춤에 쓸 세트 전체 (없으면 priced 의 세트)."""
    out = img.convert("RGB").copy()
    W, H = out.size
    labels = [str(label).strip() for _st, label in priced if str(label).strip()]
    split_x = _layout_split_x(layout_sets or [item[0] for item in priced])
    badge = _fit_badge(ImageDraw.Draw(out), labels, W, H)
    out, spots = _fit_badges(out, _unique_sets(priced, layout_sets), badge, split_x)   # 자리 없으면 사진을 줄여 여백
    d = ImageDraw.Draw(out)
    if brand:
        _draw_brand(d, brand, W, H)
    drawn = {}                                   # (줄, 열) -> 이미 그린 가격들
    for st, label in priced:
        text = str(label).strip() if label else ""
        if id(st) not in spots or text not in badge["metrics"]:
            continue
        bx, by, row, col = spots[id(st)]
        here = drawn.setdefault((row, col), [])
        if text in here:                         # 같은 자리에 같은 가격이 또 오면 (중복 세트) 한 번만
            continue
        by = min(H - badge["h"] - EDGE, by + len(here) * (badge["h"] + 4))   # 다른 가격이면 아래로 비켜서
        here.append(text)
        _draw_badge(d, text, bx, by, badge)
    return out
