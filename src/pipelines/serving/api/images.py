"""사진 읽기와 PNG 변환."""

import io
from types import SimpleNamespace

from PIL import Image

from src.pipelines.serving.api import model_path  # noqa: F401  아래 모델 코드를 불러오려면 먼저 실행돼야 한다.

from nailshot.uploads import read_design


def open_photo(model, photo: bytes) -> tuple[bytes, Image.Image]:
    """모델의 사진 읽기 함수는 업로드 객체를 받으므로, 같은 모양(.file)으로 감싸서 넘긴다."""
    return read_design(SimpleNamespace(file=io.BytesIO(photo)), model.a.ref_size)


def png_bytes(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()
