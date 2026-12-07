"""가격표 만들기와 수정. 매장 이름과 가격은 항상 프로그램이 그려서 이미지 모델이 바꾸지 못하게 한다."""

import io
import json

from PIL import Image

from src.pipelines.serving.api.images import open_photo, png_bytes
from src.pipelines.serving.common.price_table import PriceTable, embed_price_table, label_change_error
from src.pipelines.serving.common.validation import ApiError

from nailshot import result_edit
from nailshot.banner import BannerJob, open_upload, rotate_keep
from nailshot.price_sheet import assign_set_prices, parse_price_sheet_prompt, price_sheet
from nailshot.price_text import parse_prices

# 모델이 사진을 세울 때 쓰는 크기. 세트 위치가 이 사진 기준이라 같은 값을 쓴다.
SOURCE_SIZE = 2560
# 가격표는 /edit·/copy로 다시 들어온다. 이 크기면 압축이 전혀 안 되는 사진도 장당 10MB 한도를 넘지 않는다.
PRICE_TABLE_MAX_SIDE = 1600
CLEAN_PHOTO_QUALITY = 95
# 글자를 다시 그릴 때 모델의 price_sheet가 읽는 값
TIP_POINTS = ("x", "y", "ex", "ey", "bx", "by")

KEEP_TIPS_EN = (
    "\nKeep every nail tip exactly as it is: same design, shape, size and position. "
    "Do not add any text, numbers, prices or logos."
)
LABEL_CHECK_EN = (
    "A Korean nail shop owner wrote an edit request for a price table image. The image has the shop name and price "
    "labels on it. Decide whether the request asks to change, add, move, restyle, hide or remove the shop name or any "
    "price. A request that says to keep them as they are, or that is only about other parts such as the background, "
    "lighting or mood, is not such a change. If it asks for both, it is a change."
)
LABEL_CHECK_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["changes_labels"],
    "properties": {"changes_labels": {"type": "boolean"}},
}


def slim_set(nail_set: dict) -> dict:
    tips = [{name: float(tip[name]) for name in TIP_POINTS if name in tip} for tip in nail_set.get("tips", [])]
    return {"tips": tips, "tip_length": float(nail_set.get("tip_length") or 0.1)}


class PriceTableJob(BannerJob):
    """모델의 생성 작업. 가격표를 그리는 단계에서 글자를 넣기 전 사진과 배치 정보를 남긴다."""

    price_table: bytes | None = None

    def add_price_sheet(self, n, raw, turn, priced, found, layout_sets=None):
        photo = open_upload(raw, SOURCE_SIZE)
        if turn:
            photo, _ = rotate_keep(photo, turn)
        layout = {
            "priced": [[slim_set(nail_set), price] for nail_set, price in priced],
            "layout": [slim_set(nail_set) for nail_set in layout_sets or []],
            "brand": self.req["brand"],
        }
        self.price_table = price_table_png(photo, layout, self.model.a.ref_size)


def price_table_png(photo: Image.Image, layout: dict, ref_size: int) -> bytes:
    """글자 없는 사진에 매장 이름과 가격을 그리고, 다시 그릴 때 쓸 정보를 넣는다."""
    photo = photo.copy()
    photo.thumbnail((PRICE_TABLE_MAX_SIDE, PRICE_TABLE_MAX_SIDE))
    drawn = price_sheet(photo, layout["priced"], layout["brand"], layout_sets=layout["layout"],
                        style=layout.get("style"))
    # 수정할 때 모델에 보내는 크기(ref_size)까지만 보관한다.
    photo.thumbnail((ref_size, ref_size))
    clean = io.BytesIO()
    photo.save(clean, "JPEG", quality=CLEAN_PHOTO_QUALITY)
    return embed_price_table(png_bytes(drawn), PriceTable(layout, clean.getvalue()))


def asks_label_change(judge, prompt: str) -> bool:
    content = [{"type": "input_text", "text": prompt}]
    answer = judge._luna_json("label_change", LABEL_CHECK_EN, LABEL_CHECK_SCHEMA, content, label="(가격표 수정 확인)")
    return answer["changes_labels"]


def _updated_layout(layout: dict, prompt: str, field: str) -> dict | None:
    """프롬프트의 가격·라벨 스타일 변경을 저장된 가격표 배치에 누적한다."""
    style = dict(layout.get("style") or {})
    style_delta = parse_price_sheet_prompt(prompt)
    price_values, _, price_rules, _ = parse_prices(prompt)
    if not style_delta and not price_values and not price_rules:
        return None

    sets = list(layout.get("layout") or [])
    if not sets:
        raise ApiError("INVALID_REQUEST", "가격표의 네일팁 세트 정보를 찾지 못했습니다.", field=field)

    def set_key(value):
        return json.dumps(value, sort_keys=True, separators=(",", ":"))

    previous = {set_key(nail_set): price for nail_set, price in layout.get("priced", [])}
    current = [previous.get(set_key(nail_set)) for nail_set in sets]
    if len(price_values) > len(sets):
        raise ApiError("INVALID_REQUEST", f"가격은 {len(price_values)}개인데 네일팁 세트는 {len(sets)}개입니다.", field=field)
    for rule in price_rules:
        if rule.get("selector") == "set_number":
            try:
                number = int(rule.get("number") or 0)
            except (TypeError, ValueError):
                number = 0
            if not 1 <= number <= len(sets):
                raise ApiError("INVALID_REQUEST", f"세트 번호는 1부터 {len(sets)} 사이로 입력해 주세요.", field=field)

    if price_values:
        if len(price_values) == 1 and not price_rules:
            targets = [i for i, value in enumerate(current) if value is not None] or list(range(len(current)))
        elif not price_rules and len(price_values) == len(current):
            targets = list(range(len(current)))
        elif not price_rules and sum(value is not None for value in current) == len(price_values):
            targets = [i for i, value in enumerate(current) if value is not None]
        elif not price_rules:
            raise ApiError("INVALID_REQUEST", "세트 수에 맞는 전체 가격 또는 '1번 세트 4.5만원' 형식으로 입력해 주세요.", field=field)
        else:
            targets = list(range(min(len(price_values), len(current))))
        for i, value in zip(targets, price_values):
            current[i] = value

    ordered, current = assign_set_prices(sets, current, price_rules)
    style.update(style_delta)
    updated = dict(layout)
    updated["layout"] = ordered
    updated["priced"] = [[nail_set, price] for nail_set, price in zip(ordered, current) if price]
    updated["style"] = style
    return updated


def edit_price_table(model, judge, table: PriceTable, prompt: str, individual: str) -> bytes:
    """글자 없는 사진만 이미지 모델로 고친 뒤 같은 매장 이름과 가격을 다시 그린다.

    요청 판단(judge)이 틀려도 글자는 저장된 값으로 그리므로 바뀌지 않는다.
    """
    field = "imagePrompt" if individual else "commonPrompt"
    layout = _updated_layout(table.layout, prompt, field)
    if layout is not None:
        # 가격·라벨 수정은 네일 사진을 모델에 다시 그리게 하지 않고 저장된 원본에 라벨만 다시 얹는다.
        _, clean = open_photo(model, table.clean_photo)
        return price_table_png(clean, layout, model.a.ref_size)
    if asks_label_change(judge, prompt):
        raise label_change_error(individual)
    _, clean = open_photo(model, table.clean_photo)
    edited = result_edit.edit_image(model, clean, prompt + KEEP_TIPS_EN)
    return price_table_png(edited, table.layout, model.a.ref_size)
