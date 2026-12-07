"""가격표: 세트별 가격 배정, 프롬프트 스타일 해석, 사진 위 가격 배지 그리기."""
import re
from statistics import median

from PIL import ImageDraw, ImageFont

from nailshot.sheet import _price_font, sets_reading_order

# 규칙이 겹치면 더 구체적인 규칙이 이겨요 (all < 왼쪽/오른쪽/위/아래 < 모서리 · 행 · 열 < 세트 번호)
SPECIFICITY = {"all": 0, "left": 1, "right": 1, "top": 1, "bottom": 1,
               "top_left": 2, "top_right": 2, "bottom_left": 2, "bottom_right": 2,
               "row_number": 2, "column_number": 2, "set_number": 3}
SAME_COLUMN = 0.08          # 세트 가운데 x 가 이만큼(사진 폭 비율) 안이면 같은 열
PRICE_COLORS = (
    (r"연\s*핑크|연분홍|soft\s*pink|light\s*pink", (246, 211, 222)),
    (r"핑크|분홍|pink|rose", (218, 144, 171)),
    (r"베이지|아이보리|크림|beige|ivory|cream", (232, 218, 194)),
    (r"버건디|와인|burgundy|wine", (111, 40, 60)),
    (r"빨간색|빨강|레드|red", (204, 48, 59)),
    (r"주황색|주황|오렌지|orange", (232, 126, 48)),
    (r"노란색|노랑|노란|옐로|yellow", (244, 205, 67)),
    (r"라벤더|연보라|보라|purple|lavender", (174, 151, 194)),
    (r"세이지|민트|초록|녹색|green|sage|mint", (135, 164, 145)),
    (r"네이비|남색|파랑|파란색|blue|navy", (61, 85, 125)),
    (r"갈색|브라운|brown|mocha", (130, 91, 72)),
    (r"회색|그레이|grey|gray", (130, 130, 136)),
    (r"검정|검은색|블랙|black", (48, 43, 49)),
    (r"흰색|하양|화이트|white", (250, 248, 244)),
)

BACKGROUND_TARGET = re.compile(r"배경(?:색)?|바탕(?:색)?")
TEXT_TARGET = re.compile(r"글씨(?:색)?|글자(?:색)?|텍스트(?:색)?|가격\s*색|문구\s*색")
BRAND_TARGET = re.compile(r"매장명|상호명|가게\s*이름|샵\s*이름")


def _color_near_target(text, target, color_matches):
    """색상 지시를 해당 배경/글씨 표시에 연결해요 (예: 배경은 흰색, 글씨는 빨강)."""
    all_markers = [(m, True) for m in BACKGROUND_TARGET.finditer(text)]
    all_markers.extend((m, False) for m in TEXT_TARGET.finditer(text))
    if target == "brand":
        nearby = []
        for marker in BRAND_TARGET.finditer(text):
            for position, _end_position, color in color_matches:
                distance = position - marker.end() if position >= marker.end() else marker.start() - position
                if distance <= 42:
                    nearby.append((distance, color))
        return min(nearby, key=lambda item: item[0])[1] if nearby else None
    selected = []
    for position, end_position, color in color_matches:
        nearby = []
        for marker, is_background in all_markers:
            distance = (position - marker.end()) if position >= marker.end() else (marker.start() - position)
            limit = 32 if position >= marker.end() else 16
            if distance <= limit:
                nearby.append((distance, is_background == (target == "background")))
        # "흰색 배경"처럼 색상 바로 뒤에 대상명이 오면 그 대상을 우선해요.
        following = [(marker.start() - end_position, is_background == (target == "background"))
                     for marker, is_background in all_markers
                     if 0 <= marker.start() - end_position <= 8
                     and re.fullmatch(r"\s*(?:의\s*)?", text[end_position:marker.start()])]
        if following:
            distance, belongs_here = min(following, key=lambda item: item[0])
            if belongs_here:
                selected.append((distance, color))
            continue
        if nearby:
            distance, belongs_here = min(nearby, key=lambda item: item[0])
            if belongs_here:
                selected.append((distance, color))
    return min(selected, key=lambda item: item[0])[1] if selected else None


def parse_price_sheet_prompt(prompt):
    """가격표 프롬프트에서 배경색·글씨색·크기 변경을 스타일 옵션으로 바꿔요."""
    text = str(prompt or "")
    style = {}
    color_matches = []
    for pattern, color in PRICE_COLORS:
        color_matches.extend((match.start(), match.end(), color) for match in re.finditer(pattern, text, re.I))
    color_matches.sort(key=lambda item: item[0])
    bg = _color_near_target(text, "background", color_matches)
    fg = _color_near_target(text, "text", color_matches)
    brand_color = _color_near_target(text, "brand", color_matches)
    if BRAND_TARGET.search(text) and not re.search(r"가격\s*(?:표\s*)?(?:글씨|색)|라벨", text):
        fg = None
    if bg is None and fg is None and color_matches and not BRAND_TARGET.search(text):
        # 대상이 한 가지로만 특정된 문구는 해당 스타일을 지정해요.
        if BACKGROUND_TARGET.search(text) and not TEXT_TARGET.search(text):
            bg = color_matches[0][1]
        elif TEXT_TARGET.search(text) and not BACKGROUND_TARGET.search(text):
            fg = color_matches[0][1]
        elif not BACKGROUND_TARGET.search(text) and not TEXT_TARGET.search(text):
            bg = color_matches[0][1]
    if bg is not None:
        style["badge_bg"] = bg
    if fg is not None:
        style["badge_text"] = fg
    if brand_color is not None:
        style["brand_color"] = brand_color

    grow = re.search(r"키워|키우|늘려|크게|확대|크기\s*업|크게\s*해", text)
    shrink = re.search(r"줄여|작게|축소|작아지|줄이|작은\s*크기", text)
    size_requested = re.search(r"크기|사이즈|키워|키우|늘려|크게|확대|줄여|작게|축소|작아지|줄이", text)
    if size_requested:
        amount = re.search(r"(\d{1,2})\s*%", text)
        if amount and (grow or shrink):
            factor = 1 + int(amount.group(1)) / 100 if grow else 1 - int(amount.group(1)) / 100
            factor = max(0.5, min(1.5, factor))
        elif re.search(r"반으로|절반", text):
            factor = 0.5
        elif re.search(r"(?:조금|살짝|약간).{0,10}(?:작게|줄여|축소)|(?:작게|줄여|축소).{0,10}(?:조금|살짝|약간)", text):
            factor = 0.85
        elif re.search(r"(?:조금|살짝|약간).{0,10}(?:크게|키워|늘려)|(?:크게|키워|늘려).{0,10}(?:조금|살짝|약간)", text):
            factor = 1.15
        elif grow:
            factor = 1.2
        elif shrink:
            factor = 0.8
        else:
            factor = None
        store_size = bool(BRAND_TARGET.search(text)) and bool(re.search(r"매장명|상호명|가게\s*이름|샵\s*이름", text))
        if factor is not None:
            if store_size:
                style["brand_scale"] = factor
            else:
                style["badge_scale"] = factor
    return style


# ---------------------------------------------------------------------------------------------- 가격 배정
def _tips(st):
    return [t for t in st.get("tips", []) if "x" in t and "y" in t]


def _set_center(st):
    """세트 -> (가운데 x, 가운데 y, 팁 길이). 0~1 비율."""
    tips = _tips(st)
    if not tips:
        return 0.5, 0.5, 0.1
    return (median(float(t["x"]) for t in tips), sum(float(t["y"]) for t in tips) / len(tips),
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


def _column_split(centers):
    """가장 큰 x 공백이 뚜렷하고 양쪽에 각각 2세트 이상이면 두 열로 봐요."""
    centers = sorted(centers)
    if len(centers) < 4: return None
    gaps = [centers[i + 1] - centers[i] for i in range(len(centers) - 1)]
    split_i = max(range(len(gaps)), key=gaps.__getitem__)
    if split_i < 1 or split_i >= len(centers) - 2: return None
    within = gaps[:split_i] + gaps[split_i + 1:]
    typical = sorted(within)[len(within) // 2] if within else 0.0
    return ((centers[split_i] + centers[split_i + 1]) / 2
            if gaps[split_i] > max(0.12, typical * 1.8) else None)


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
    split_x = _layout_split_x(ordered) or 0.5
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
    """각 행의 좌우 세트 간격으로 2열을 찾고, 어려우면 x 중심 분포를 사용해요."""
    ordered = list(sets)
    xy = [_set_center(st) for st in ordered]
    if not xy: return None
    n_rows, row_of = _rows(xy)
    candidates = []
    for row in range(n_rows):
        indices = sorted((i for i in range(len(xy)) if row_of[i] == row), key=lambda i: xy[i][0])
        gaps = [xy[b][0] - xy[a][0] for a, b in zip(indices, indices[1:])]
        if not gaps: continue
        split_i = max(range(len(gaps)), key=gaps.__getitem__)
        within = gaps[:split_i] + gaps[split_i + 1:]
        typical = sorted(within)[len(within) // 2] if within else 0.0
        if gaps[split_i] > max(0.12, typical * 1.8):
            candidates.append((xy[indices[split_i]][0] + xy[indices[split_i + 1]][0]) / 2)
    if len(candidates) >= 2: return median(candidates)
    return _column_split([x for x, _y, _length in xy])


def _measure(d, labels, font):
    out = {}
    for text in labels:
        left, top, right, bottom = d.textbbox((0, 0), text, font=font, stroke_width=1)
        out[text] = (left, top, right - left, bottom - top)
    return out


def _pads(font_size):
    return max(6, int(font_size * 0.21)), max(4, int(font_size * 0.12))


def _fit_badge(d, labels, W, H, scale=1.0):
    """모든 배지를 같은 크기로: 가장 긴 가격이 사진 폭의 18% 안에 들 때까지 글자를 줄여요."""
    scale = max(0.5, min(1.5, float(scale or 1.0)))
    size = max(11, int(round(min(W, H) * 0.030 * scale)))
    font = _price_font(size)
    metrics, (padx, pady) = _measure(d, labels, font), _pads(size)
    while metrics and max(v[2] for v in metrics.values()) + 2 * padx > W * 0.18 and size > 11:
        size -= 2
        font = _price_font(size)
        metrics, (padx, pady) = _measure(d, labels, font), _pads(size)
    return {"font": font, "size": size, "metrics": metrics,
            "w": max((v[2] for v in metrics.values()), default=0) + 2 * padx,
            "h": max((v[3] for v in metrics.values()), default=0) + 2 * pady}


def _draw_brand(d, brand, W, H, color=None, scale=1.0, center_y=None):
    title = str(brand).strip()[:50]
    scale = max(0.5, min(1.8, float(scale or 1.0)))
    size = max(14, int(min(W, H) * 0.055 * scale))
    font = _brand_font(size)
    box = d.textbbox((0, 0), title, font=font)
    while box[2] - box[0] > W * 0.82 and size > 14:
        size -= 2
        font = _brand_font(size)
        box = d.textbbox((0, 0), title, font=font)
    tw, th = box[2] - box[0], box[3] - box[1]
    fill = tuple(color) if color else (48, 43, 47)
    light = sum(fill) / 3 > 165
    outline = (35, 27, 36) if light else (248, 246, 242)
    cy = int(H * 0.075) if center_y is None else int(center_y)
    d.text(((W - tw) / 2 - box[0], max(int(H * 0.025), cy - th / 2) - box[1]), title,
           font=font, fill=fill, stroke_width=max(1, H // 1600), stroke_fill=outline)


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


def _set_position_key(st):
    """별도 JSON 객체로 저장된 같은 세트를 좌표로 연결한다."""
    tips = tuple(tuple(round(float(t.get(key, 0.0)), 8)
                       for key in ("x", "y", "ex", "ey", "bx", "by")) for t in _tips(st))
    return tips, round(float(st.get("tip_length") or 0.1), 8)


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


def _draw_badge(d, text, bx, by, badge, background, foreground=None):
    left, top, tw, th = badge["metrics"][text]
    size, bw, bh = badge["size"], badge["w"], badge["h"]
    r, g, b = background
    light = (r * 299 + g * 587 + b * 114) / 1000 > 165
    text_color = tuple(foreground) if foreground else ((42, 38, 43) if light else (255, 255, 255))
    text_light = sum(text_color) / 3 > 165
    stroke_color = (35, 27, 36) if text_light else (255, 250, 242)
    d.rounded_rectangle((bx, by, bx + bw, by + bh), radius=max(7, int(size * 0.24)),
                        fill=background, outline=(255, 250, 242), width=max(2, size // 18))
    d.text((bx + (bw - tw) / 2 - left, by + (bh - th) / 2 - top), text, font=badge["font"],
           fill=text_color, stroke_width=1, stroke_fill=stroke_color)


def _side_center_badge_positions(sets, badge, W, H):
    ordered = sets_reading_order(sets)
    xy = {_set_position_key(st): _set_center(st) for st in ordered}
    boxes = {}
    for st in ordered:
        key = _set_position_key(st)
        xs, ys = _tip_extent(_tips(st), W, H)
        if not xs or not ys:
            cx, cy, length = xy[key]; xs = [(cx-.04)*W, (cx+.04)*W]; ys = [(cy-length/2)*H, (cy+length/2)*H]
        pad = .22 * xy[key][2] * H
        boxes[key] = (max(0, min(xs)-pad), min(W, max(xs)+pad), max(0, min(ys)-pad), min(H, max(ys)+pad))
    split = _layout_split_x(ordered)
    left = {_set_position_key(st) for st in ordered if split is not None and xy[_set_position_key(st)][0] < split}
    right = {_set_position_key(st) for st in ordered if _set_position_key(st) not in left}
    gap = max(6, int(badge["size"] * .35))
    lx = min((boxes[_set_position_key(st)][0] for st in ordered if _set_position_key(st) in left), default=0) - gap - badge["w"]
    rx = max((boxes[_set_position_key(st)][1] for st in ordered if _set_position_key(st) in right), default=W) + gap
    positions = {_set_position_key(st): (int(max(4, min(W-badge["w"]-4, lx if _set_position_key(st) in left else rx))),
                                          int(max(4, min(H-badge["h"]-4, (boxes[_set_position_key(st)][2]+boxes[_set_position_key(st)][3]-badge["h"])/2))))
                 for st in ordered}
    for side in (left, right):
        members = sorted((st for st in ordered if _set_position_key(st) in side), key=lambda st: xy[_set_position_key(st)][1])
        if not members: continue
        sep = badge["h"] + gap
        max_center = H - 4 - badge["h"]/2; min_center = 4 + badge["h"]/2
        if len(members) > 1: sep = min(sep, max(0, max_center-min_center)/(len(members)-1))
        centers = [max(min_center, min(max_center, (boxes[_set_position_key(st)][2]+boxes[_set_position_key(st)][3])/2)) for st in members]
        for i in range(1, len(centers)): centers[i] = max(centers[i], centers[i-1]+sep)
        if centers[-1] > max_center:
            centers[-1] = max_center
            for i in range(len(centers)-2, -1, -1): centers[i] = min(centers[i], centers[i+1]-sep)
        for st, cy in zip(members, centers):
            key = _set_position_key(st)
            x, _ = positions[key]; positions[key] = (x, int(round(cy-badge["h"]/2)))
    return positions


def _expanded_canvas(img, priced, sets, badge, brand):
    W, H = img.size; ordered = sets_reading_order(sets)
    if not ordered: return img, priced, sets, 0, None
    boxes = {}
    for st in ordered:
        xs, ys = _tip_extent(_tips(st), W, H)
        if not xs or not ys:
            cx, cy, length = _set_center(st); xs=[(cx-.04)*W,(cx+.04)*W]; ys=[(cy-length/2)*H,(cy+length/2)*H]
        pad=.22*_set_center(st)[2]*H; boxes[id(st)]=(max(0,min(xs)-pad),min(W,max(xs)+pad),max(0,min(ys)-pad),min(H,max(ys)+pad))
    split=_layout_split_x(ordered); left=[st for st in ordered if split is not None and _set_center(st)[0]<split]; right=[st for st in ordered if st not in left]
    gap=max(6,int(badge["size"]*.35)); lp=max(0,int(badge["w"]+gap+4-min((boxes[id(st)][0] for st in left),default=badge["w"]+gap+4)))
    rp=max(0,int(max((boxes[id(st)][1] for st in right),default=W)+gap+badge["w"]+4-W))
    brand_cy=int(H*.075); top=0
    if brand:
        probe=ImageDraw.Draw(img); title=str(brand).strip()[:50]; size=max(18,int(min(W,H)*.055))
        font=_brand_font(size); tb=probe.textbbox((0,0),title,font=font)
        while tb[2]-tb[0]>W*.82 and size>14: size-=2; font=_brand_font(size); tb=probe.textbbox((0,0),title,font=font)
        th=tb[3]-tb[1]; brand_cy=max(int(H*.075),int(H*.025)+th/2); bottom=brand_cy+th/2
        if bottom+8>=min((box[2] for box in boxes.values()),default=H): top=max(0,int(bottom+12-min(box[2] for box in boxes.values())))
    if not (lp or rp or top): return img,priced,sets,0,None
    rgb=img.convert("RGB"); sample=max(1,min(W,H)//40)
    corners=[rgb.crop((x,y,x+sample,y+sample)).resize((1,1)).getpixel((0,0)) for x,y in ((0,0),(W-sample,0),(0,H-sample),(W-sample,H-sample))]
    bg=tuple(sorted(c[i] for c in corners)[len(corners)//2] for i in range(3)); out=Image.new("RGB",(W+lp+rp,H+top),bg); out.paste(rgb,(lp,top))
    moved={}
    def move(st):
        if id(st) in moved:return moved[id(st)]
        v=dict(st); ts=[]
        for tip in _tips(st):
            t=dict(tip)
            for k in ("x","ex","bx"):
                if k in t:t[k]=(float(t[k])*W+lp)/out.width
            for k in ("y","ey","by"):
                if k in t:t[k]=(float(t[k])*H+top)/out.height
            ts.append(t)
        v["tips"]=ts
        if v.get("tip_length") is not None:v["tip_length"]=float(v["tip_length"])*H/out.height
        moved[id(st)]=v; return v
    return out,[(move(st),p) for st,p in priced],[move(st) for st in sets],top,brand_cy


def price_sheet(img, priced, brand="", layout_sets=None, style=None):
    """원본 사진 안에 매장명과 균일한 가격 배지를 표시하고 네일 팁은 가리지 않아요.
    priced = [(세트 인식 결과, '5.0')], layout_sets = 2열 판단에 쓸 세트 전체 (없으면 priced 의 세트)."""
    style = style or {}
    out = img.convert("RGB").copy()
    W, H = out.size
    d = ImageDraw.Draw(out)
    labels = [str(label).strip() for _st, label in priced if str(label).strip()]
    badge = _fit_badge(d, labels, W, H, style.get("badge_scale", 1.0))
    badge_bg = tuple(style.get("badge_bg") or (48, 37, 49))
    sets = layout_sets or [item[0] for item in priced]
    out, priced, sets, top_pad, brand_center = _expanded_canvas(out, priced, sets, badge, brand)
    W,H=out.size; d=ImageDraw.Draw(out); split_x=_layout_split_x(sets)
    positions=_side_center_badge_positions(sets,badge,W,H)
    if brand: _draw_brand(d,brand,W,H,style.get("brand_color"),style.get("brand_scale",1.0),center_y=brand_center if top_pad else None)
    for st, label in priced:
        ts = _tips(st)
        text = str(label).strip() if label else ""
        if not ts or text not in badge["metrics"]:
            continue
        bx, by = positions.get(_set_position_key(st), _badge_xy(st, ts, W, H, badge, split_x))
        _draw_badge(d, text, bx, by, badge, badge_bg, style.get("badge_text"))
    return out
