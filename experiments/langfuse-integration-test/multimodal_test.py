"""이미지(멀티모달) 기록이 Langfuse에 저장되고 화면에 보이는지 확인합니다.

빨강/파랑 반반 테스트 이미지를 코드로 만들어서 두 가지 방식으로 보냅니다.
  1) OpenAI Responses API에 이미지를 넣어 호출 (자동 기록)
  2) LangfuseMedia로 기록에 이미지를 직접 첨부
실제 고객 사진은 쓰지 않습니다. 팀 OpenAI 예산을 쓰므로 반복 실행하지 마세요.

필요한 것: .env에 LANGFUSE 키 3개 + OPENAI_API_KEY + OPENAI_TEXT_MODEL
실행: python multimodal_test.py
"""

import base64
import os
import struct
import zlib

from dotenv import load_dotenv

load_dotenv()

from langfuse import get_client
from langfuse.media import LangfuseMedia
from langfuse.openai import OpenAI


def make_test_png(width: int = 64, height: int = 64) -> bytes:
    """왼쪽 빨강, 오른쪽 파랑인 PNG 이미지를 만듭니다."""
    row = b"\x00" + b"".join(
        b"\xff\x00\x00" if x < width // 2 else b"\x00\x00\xff" for x in range(width)
    )

    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(row * height))
        + chunk(b"IEND", b"")
    )


for name in ("OPENAI_API_KEY", "OPENAI_TEXT_MODEL"):
    if not os.getenv(name):
        raise SystemExit(f"{name}가 없습니다. .env에 추가한 뒤 다시 실행하세요.")

langfuse = get_client()
if not langfuse.auth_check():
    raise SystemExit("Langfuse 인증 실패: .env의 키 3개와 LANGFUSE_BASE_URL을 확인하세요.")

client = OpenAI()
image = make_test_png()
data_uri = "data:image/png;base64," + base64.b64encode(image).decode()

with langfuse.start_as_current_observation(
    name="multimodal-test",
    as_type="span",
    input={"image": LangfuseMedia(content_bytes=image, content_type="image/png")},
) as root:
    response = client.responses.create(
        model=os.environ["OPENAI_TEXT_MODEL"],
        input=[
            {
                "role": "user",
                "content": [
                    {"type": "input_image", "image_url": data_uri},
                    {"type": "input_text", "text": "이 이미지의 색을 한 문장으로 말해줘."},
                ],
            }
        ],
    )
    root.update(output=response.output_text)
    trace_url = langfuse.get_trace_url()

print(response.output_text)

langfuse.flush()
print("기록 전송 완료:", trace_url)
print("링크를 열어 Input 칸에 빨강/파랑 사각형이 보이면 정상입니다.")
