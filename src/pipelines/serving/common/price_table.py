"""가격표 PNG 안에 매장 이름·가격의 배치 정보를 보이지 않게 넣고 읽는다.

/edit 요청에는 이미지 종류가 없고, 이미지 모델이 가격표를 다시 그리면 매장 이름과 가격이 바뀔 수 있다.
그래서 글자를 다시 그리는 데 필요한 정보를 가격표 파일 안에 넣어 둔다.
웹은 받은 파일을 그대로 보관했다가 보내므로, 파일 안의 정보는 서버를 다시 켜도 남는다.
"""

import json
import struct
import zlib
from dataclasses import dataclass

from src.pipelines.serving.common.validation import PNG_SIGNATURE, ApiError

# PNG 규칙에 따른 보조(o)·비공개(c) 청크라서, 이 정보를 모르는 프로그램은 무시하고 그림만 읽는다.
CHUNK_KIND = b"ocPt"
# PNG는 시그니처 다음에 항상 25바이트 IHDR 청크가 온다. 정보는 그 바로 뒤에 넣는다.
HEADER_END = len(PNG_SIGNATURE) + 25


@dataclass(frozen=True)
class PriceTable:
    """layout은 글자를 다시 그릴 정보(가격·위치·매장 이름), clean_photo는 글자를 넣기 전 사진이다."""

    layout: dict
    clean_photo: bytes


def embed_price_table(png: bytes, table: PriceTable) -> bytes:
    layout = json.dumps(table.layout, ensure_ascii=False).encode("utf-8")
    body = struct.pack(">I", len(layout)) + layout + table.clean_photo
    crc = zlib.crc32(CHUNK_KIND + body)
    chunk = struct.pack(">I", len(body)) + CHUNK_KIND + body + struct.pack(">I", crc)
    return png[:HEADER_END] + chunk + png[HEADER_END:]


def read_price_table(image: bytes) -> PriceTable | None:
    """가격표가 아니면 None. /edit 입력 검사가 청크의 길이와 CRC를 이미 확인했다."""
    start = HEADER_END + 8
    if not image.startswith(PNG_SIGNATURE) or image[HEADER_END + 4 : start] != CHUNK_KIND:
        return None
    length = struct.unpack(">I", image[HEADER_END : HEADER_END + 4])[0]
    body = image[start : start + length]
    layout_end = 4 + struct.unpack(">I", body[:4])[0]
    return PriceTable(json.loads(body[4:layout_end]), body[layout_end:])


def label_change_error(individual_prompt: str) -> ApiError:
    """가격표의 매장 이름이나 가격을 바꿔 달라는 요청. 문제가 된 프롬프트 필드를 가리킨다."""
    return ApiError(
        "PRICE_TABLE_NOT_EDITABLE",
        "가격표의 매장 이름과 가격은 수정할 수 없습니다. 배경 등 다른 부분만 요청해 주세요.",
        field="imagePrompt" if individual_prompt else "commonPrompt",
    )
