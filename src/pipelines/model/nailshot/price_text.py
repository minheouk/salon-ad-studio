"""추가 요청 글에서 가격 · 세트 수 · 가격 위치 규칙을 정규식으로 읽어요.
실제 서버는 luna 가 읽고(luna.py read_prices), 여기 규칙은 --fake 화면 확인과 '다른 장면 추천'의 글 정리에 써요."""
import re

PRICE_RE = re.compile(r"(?<![\d.])(\d[\d,]*(?:\.\d+)?)\s*(만원|만\s*(\d+)\s*천원?|만|원|₩)")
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
    (re.compile(r"(\d+)\s*(?:번|번째)\s*(?:세트)?"), "set_number"),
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
    """가격 바로 앞 글 -> (selector, number). 위치 말이 없으면 ('', '')."""
    for pattern, selector in SELECTORS:
        m = pattern.search(lead)
        if m:
            return selector, (m.group(1) if m.groups() else "")
    return "", ""


def parse_prices(text):
    """글 -> (위치 없는 가격 라벨, 나머지 글, 위치 규칙, 세트 수). luna read_prices 와 같은 모양."""
    text = str(text or "").strip()
    labels, rules, previous = [], [], 0
    for match in PRICE_RE.finditer(text):
        labels.append(price_label(match))
        selector, number = selector_of(text[previous:match.start()])
        previous = match.end()
        if selector:
            rules.append({"selector": selector, "number": number, "price": labels[-1]})
    rest = SET_COUNT_WORDS.sub("", PRICE_RE.sub("", text))
    rest = PRICE_INTRO.sub("", TARGET_WORDS.sub("", rest)).strip(" ,，/·")
    assigned = {r["price"] for r in rules}
    return [v for v in labels if v not in assigned], rest, rules, expected_set_count(text)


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
