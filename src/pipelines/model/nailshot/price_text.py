"""추가 요청 글에서 가격 · 세트 수 · 가격 위치 규칙을 정규식으로 읽어요.
실제 서버는 luna 가 읽고(luna.py read_prices), 여기 규칙은 --fake 화면 확인과 '다른 장면 추천'의 글 정리에 써요."""
import re

PRICE_RE = re.compile(r"(?<![\d.\-])(\d[\d,]*(?:\.\d+)?)\s*(만원|만\s*(\d+)\s*천\s*원?|만|원|₩)")
PRICE_SEQUENCE_RE = re.compile(r"(?<![\d.\-])((?:\d[\d,]*(?:\.\d+)?\s*[/／,，·]\s*)+\d[\d,]*(?:\.\d+)?)\s*(만원|만\s*(\d+)\s*천\s*원?|만|원|₩)")
BARE_PRICE_SEQUENCE_RE = re.compile(r"(?<![\d.\-])(\d+(?:\.\d+)?(?:\s*[,，/／·]\s*\d+(?:\.\d+)?)+)(?![\d.%])")
BARE_PRICE_RE = re.compile(r"(?<![\d.\-])(\d[\d,]*(?:\.\d+)?)(?![\d.%])")
SET_COUNT_RES = (re.compile(r"(?:총|전체|예상)\s*(\d+)\s*(?:개\s*)?세트"),
                 re.compile(r"(?:총|전체)\s*세트\s*(\d+)\s*개"),
                 re.compile(r"(?:네일\s*팁\s*)?세트\s*(?:수\s*)?(?:는|가|이|[:：])?\s*(\d+)\s*개"))
SET_COUNT_WORDS = re.compile(r"(?:총|전체|예상)\s*\d+\s*(?:개\s*)?세트|(?:총|전체)\s*세트\s*\d+\s*개|"
                             r"(?:네일\s*팁\s*)?세트\s*(?:수\s*)?(?:는|가|이|[:：])?\s*\d+\s*개")
LOOSE_SET_COUNT_WORDS = re.compile(r"(?:총|전체|예상)?\s*\d+\s*(?:개\s*)?세트|"
                                   r"(?:네일\s*팁\s*)?세트\s*(?:수\s*)?(?:는|가|이|[:：])?\s*\d+\s*개")
TARGET_WORDS = re.compile(r"(?:왼쪽|오른쪽|좌측|우측|위쪽|아래쪽|상단|하단|윗줄|아랫줄|전부|모두|전체|모든\s*세트|"
                          r"각\s*세트|세트마다)\s*(?:전체\s*)?(?:세트|열|줄)?")
PRICE_INTRO = re.compile(r"가격\s*[:：]?")
SAME_PRICE_WORDS = re.compile(r"전부|모두|모든\s*세트|각\s*세트|세트마다|각각|동일(?:하게|한)?|같은\s*가격")

# 가격 앞 글 -> 가격 위치 규칙. 위에서부터 먼저 맞는 것 (숫자 그룹이 있으면 number)
SELECTORS = (
    (re.compile(r"왼쪽\s*(?:위|상단)|좌측\s*상단"), "top_left"),
    (re.compile(r"오른쪽\s*(?:위|상단)|우측\s*상단"), "top_right"),
    (re.compile(r"왼쪽\s*(?:아래|하단)|좌측\s*하단"), "bottom_left"),
    (re.compile(r"오른쪽\s*(?:아래|하단)|우측\s*하단"), "bottom_right"),
    (re.compile(r"(\d+)\s*(?:번|번째)\s*세트"), "set_number"),
    (re.compile(r"(\d+)\s*(?:번|번째)(?!\s*(?:세트|줄|행|열))"), "set_number"),
    (re.compile(r"(\d+)\s*세트"), "set_number"),
    (re.compile(r"세트\s*(\d+)"), "set_number"),
    (re.compile(r"(\d+)\s*(?:번|번째)?\s*(?:줄|행)"), "row_number"),
    (re.compile(r"(\d+)\s*(?:번|번째)?\s*열"), "column_number"),
    (re.compile(r"왼쪽|좌측"), "left"),
    (re.compile(r"오른쪽|우측"), "right"),
    (re.compile(r"위쪽|상단|윗줄"), "top"),
    (re.compile(r"아래쪽|하단|아랫줄"), "bottom"),
    (re.compile(r"전부|모두|모든\s*세트|각\s*세트|세트마다|전체\s*세트"), "all"),
)


def expected_set_count(text):
    """'총 10세트' 같은 세트 수. 없으면 0."""
    for pattern in SET_COUNT_RES:
        m = pattern.search(text)
        if m:
            return int(m.group(1))
    return 0


def price_label(match):
    """정규식 가격 하나 -> 만원 단위 라벨 ('6.5', '5.0')"""
    value = float(match.group(1).replace(",", ""))
    if match.group(2).replace(" ", "").startswith("만"):
        value += float(match.group(3) or 0) / 10
    elif value >= 1000:
        value /= 10000
    s = f"{value:.2f}".rstrip("0").rstrip(".")
    return s + ("" if "." in s else ".0")


def selector_of(lead):
    """가격 바로 앞 글에서 가장 가까운 위치 규칙을 골라요."""
    candidates = []
    for priority, (pattern, selector) in enumerate(SELECTORS):
        for match in pattern.finditer(lead):
            number = next((group for group in match.groups() if group is not None), "")
            candidates.append((match.start(), -priority, selector, number))
    if not candidates:
        return "", ""
    _position, _priority, selector, number = max(candidates)
    return selector, number


def parse_prices(text):
    """글 -> (위치 없는 가격 라벨, 나머지 글, 위치 규칙, 세트 수). luna read_prices 와 같은 모양."""
    text = str(text or "").strip()
    expressions = []
    sequences = list(PRICE_SEQUENCE_RE.finditer(text))
    for match in sequences:
        if re.fullmatch(r"\d{1,3},\d{3}", match.group(1).strip()):
            continue  # 단위 없는 65,000은 가격 목록이 아니라 천 단위 숫자예요.
        unit = match.group(2)
        thousand = match.group(3) or "0"
        unit_plain = unit.replace(" ", "")
        values = []
        for number in re.findall(r"\d[\d,]*(?:\.\d+)?", match.group(1)):
            value = float(number.replace(",", ""))
            if unit_plain.startswith("만"):
                value += float(thousand) / 10
            elif value >= 1000:
                value /= 10000
            label = f"{value:.2f}".rstrip("0").rstrip(".")
            values.append(label + ("" if "." in label else ".0"))
        expressions.append((match.start(), match.end(), values))
    for match in PRICE_RE.finditer(text):
        if any(match.start() < seq.end() and match.end() > seq.start() for seq in sequences):
            continue
        expressions.append((match.start(), match.end(), [price_label(match)]))
    for match in BARE_PRICE_SEQUENCE_RE.finditer(text):
        if re.fullmatch(r"\d{1,3},\d{3}", match.group(1).strip()):
            continue  # 단위 없는 65,000은 가격 목록이 아니라 천 단위 숫자예요.
        if any(match.start() < end and match.end() > start for start, end, _ in expressions):
            continue
        prefix = text[max(0, match.start() - 24):match.start()]
        has_price_context = bool(re.search(r"가격\s*(?:은|는|을|를|:|：)?\s*$", prefix))
        is_explicit_slash_list = bool(re.search(r"[/／]", match.group(1)))
        if not has_price_context and not is_explicit_slash_list:
            continue
        values = [f"{float(value):.2f}".rstrip("0").rstrip(".") for value in
                  re.findall(r"\d+(?:\.\d+)?", match.group(1))]
        values = [value + ("" if "." in value else ".0") for value in values]
        expressions.append((match.start(), match.end(), values))
    for match in BARE_PRICE_RE.finditer(text):
        if any(match.start() < end and match.end() > start for start, end, _ in expressions):
            continue
        prefix = text[max(0, match.start() - 24):match.start()]
        if not re.search(r"가격\s*(?:은|는|을|를|:|：)?\s*$", prefix):
            continue
        value = float(match.group(1).replace(",", ""))
        if value >= 1000:
            value /= 10000
        label = f"{value:.2f}".rstrip("0").rstrip(".")
        expressions.append((match.start(), match.end(), [label + ("" if "." in label else ".0")]))
    expressions.sort(key=lambda item: item[0])

    # "1/2/3만원이던 걸 3/2/1만원으로 변경"처럼 과거 가격과 새 가격을 함께 적으면
    # 전환 표현 뒤의 가격 목록을 적용해요.
    pivots = re.finditer(r"(?:이었던|이였던|였던|이던|이었는데|이였는데|였는데|이었지만|이였지만)"
                         r"(?:\s*가격)?\s*(?:걸|것을|거를)?|기존\s*가격.{0,20}?(?:을|은|에서)\s*|에서\s*", text)
    pivot_ends = [m.end() for m in pivots]
    if len(expressions) > 1:
        cut = max((p for p in pivot_ends if any(a < p for a, _, _ in expressions)
                   and any(a >= p for a, _, _ in expressions)), default=0)
        if cut:
            expressions = [item for item in expressions if item[0] >= cut]

    labels, rules, previous = [], [], 0
    for start, end, values in expressions:
        selector, number = selector_of(text[previous:start])
        previous = end
        if selector and values:
            rules.append({"selector": selector, "number": number, "price": values[0]})
            labels.extend(values[1:])
        else:
            labels.extend(values)
    rest = SET_COUNT_WORDS.sub("", BARE_PRICE_SEQUENCE_RE.sub("", PRICE_RE.sub("", text)))
    rest = PRICE_INTRO.sub("", TARGET_WORDS.sub("", rest)).strip(" ,，/·")
    return labels, rest, rules, expected_set_count(text)


def strip_prices(desc):
    """추가 요청에서 가격 · 세트 수 말만 빼요 (배경 · 음료 요청만 남김)."""
    text = PRICE_RE.sub("", desc or "")
    text = LOOSE_SET_COUNT_WORDS.sub("", text)
    return PRICE_INTRO.sub("", text).strip(" ,，/·")


def repeat_price_for_all(prices, rules, original_desc):
    """'모든 세트 같은 가격' 요청이면 True -> 첫 가격을 모든 세트에."""
    if any(r.get("selector") == "all" for r in rules):
        return True
    return bool(prices and SAME_PRICE_WORDS.search(original_desc or ""))
