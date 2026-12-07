"""OpenAI 실제 호출이 Langfuse에 자동으로 기록되는지 확인합니다.

서비스와 같은 방식(OpenAI Responses API, 모델은 OPENAI_TEXT_MODEL)으로 한 번 호출합니다.
팀 OpenAI 예산(총 30달러)을 쓰므로 반복 실행하지 마세요. 연결만 볼 때는 mock_trace.py를 씁니다.

필요한 것: .env에 LANGFUSE 키 3개 + OPENAI_API_KEY + OPENAI_TEXT_MODEL
실행: python test_langfuse.py
"""

import os

from dotenv import load_dotenv

load_dotenv()

from langfuse import get_client
from langfuse.openai import OpenAI  # openai 대신 이걸 import하면 호출이 자동 기록됩니다

for name in ("OPENAI_API_KEY", "OPENAI_TEXT_MODEL"):
    if not os.getenv(name):
        raise SystemExit(f"{name}가 없습니다. .env에 추가한 뒤 다시 실행하세요.")

langfuse = get_client()
if not langfuse.auth_check():
    raise SystemExit("Langfuse 인증 실패: .env의 키 3개와 LANGFUSE_BASE_URL을 확인하세요.")

client = OpenAI()

with langfuse.start_as_current_observation(name="openai-test", as_type="span") as root:
    response = client.responses.create(
        model=os.environ["OPENAI_TEXT_MODEL"],
        input="Langfuse가 무엇인지 한 문장으로 설명해 줘.",
    )
    root.update(output=response.output_text)
    trace_url = langfuse.get_trace_url()

print(response.output_text)

# 기록 전송 (빠뜨리면 기록이 안 보일 수 있습니다)
langfuse.flush()
print("기록 전송 완료:", trace_url)
