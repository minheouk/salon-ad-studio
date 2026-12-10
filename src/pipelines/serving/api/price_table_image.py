"""가격표 만들기와 수정. 매장 이름과 가격은 항상 프로그램이 그려서 이미지 모델이 바꾸지 못하게 한다."""

import io

from PIL import Image

from src.pipelines.serving.api.images import open_photo, png_bytes
from src.pipelines.serving.common.price_table import PriceTable, embed_price_table, label_change_error

from nailshot import result_edit
from nailshot.banner import BannerJob, open_upload, rotate_keep
from nailshot.price_sheet import price_sheet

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
    drawn = price_sheet(photo, layout["priced"], layout["brand"], layout_sets=layout["layout"])
    # 수정할 때 모델에 보내는 크기(ref_size)까지만 보관한다.
    photo.thumbnail((ref_size, ref_size))
    clean = io.BytesIO()
    photo.save(clean, "JPEG", quality=CLEAN_PHOTO_QUALITY)
    return embed_price_table(png_bytes(drawn), PriceTable(layout, clean.getvalue()))


def asks_label_change(judge, prompt: str) -> bool:
    content = [{"type": "input_text", "text": prompt}]
    answer = judge._luna_json("label_change", LABEL_CHECK_EN, LABEL_CHECK_SCHEMA, content, label="(가격표 수정 확인)")
    return answer["changes_labels"]


def edit_price_table(model, judge, table: PriceTable, prompt: str, individual: str, stop=lambda: None) -> bytes:
    """글자 없는 사진만 이미지 모델로 고친 뒤 같은 매장 이름과 가격을 다시 그린다.

    요청 판단(judge)이 틀려도 글자는 저장된 값으로 그리므로 바뀌지 않는다.
    stop은 판단 호출과 이미지 호출 사이에 불러, 중지 요청(AI-04)이 왔으면 이미지 비용을 쓰기 전에 멈춘다.
    """
    if asks_label_change(judge, prompt):
        raise label_change_error(individual)
    stop()
    _, clean = open_photo(model, table.clean_photo)
    edited = result_edit.edit_image(model, clean, prompt + KEEP_TIPS_EN)
    return price_table_png(edited, table.layout, model.a.ref_size)
