"""가격표 PNG에 보이지 않는 표시를 넣어, /edit에 가격표가 오면 거절한다.

/edit 요청에는 이미지 종류가 없다. 이미지 모델이 가격표를 다시 그리면 매장 이름과 가격이 바뀔 수 있어서 막아야 한다.
웹은 받은 파일을 그대로 보관했다가 보내므로, 파일 안의 표시는 서버를 다시 켜도 남는다.
"""

import struct
import zlib

from src.pipelines.serving.common.validation import PNG_SIGNATURE, ApiError

# PNG 텍스트 청크(tEXt): 이름, 0바이트, 값
MARKER_BODY = b"Onecut-Type\x00price_table"
MARKER_CHUNK = (
    struct.pack(">I", len(MARKER_BODY))
    + b"tEXt"
    + MARKER_BODY
    + struct.pack(">I", zlib.crc32(b"tEXt" + MARKER_BODY))
)
# PNG는 시그니처 다음에 항상 25바이트 IHDR 청크가 온다. 표시는 그 바로 뒤에 넣는다.
HEADER_END = len(PNG_SIGNATURE) + 25


def mark_price_table(png: bytes) -> bytes:
    return png[:HEADER_END] + MARKER_CHUNK + png[HEADER_END:]


def check_not_price_table(image: bytes) -> None:
    if image[HEADER_END:].startswith(MARKER_CHUNK):
        raise ApiError(
            "PRICE_TABLE_NOT_EDITABLE",
            "가격표의 매장 이름과 가격은 수정할 수 없습니다. 네일팁 이미지를 선택해 주세요.",
            field="image",
        )
