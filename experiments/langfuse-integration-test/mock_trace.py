"""LLM 키 없이 Langfuse에 기록이 쌓이는지 확인하는 모의 요청.

실제 모델을 부르지 않고, 가짜 생성 기록(generation) 하나를 Langfuse로 보냅니다.
비용이 들지 않으므로 처음 연결을 확인할 때 이 파일부터 실행합니다.

실행: python mock_trace.py
"""

import time

from dotenv import load_dotenv

load_dotenv()

from langfuse import get_client  # .env를 먼저 읽어야 합니다

langfuse = get_client()

# 1) 키와 주소가 맞는지 확인
if not langfuse.auth_check():
    raise SystemExit("Langfuse 인증 실패: .env의 키 3개와 LANGFUSE_BASE_URL을 확인하세요.")
print("Langfuse 인증 성공")

# 2) 요청 하나를 흉내 내는 기록 남기기
with langfuse.start_as_current_observation(
    name="mock-request",
    as_type="span",
    input={"prompt": "모의 요청입니다"},
    metadata={"source": "mock_trace.py"},
) as root:
    with langfuse.start_as_current_observation(
        name="mock-llm-call",
        as_type="generation",
        model="mock-model",
        input=[{"role": "user", "content": "Langfuse 연결 확인"}],
    ) as gen:
        time.sleep(0.3)  # 모델이 답하는 시간 흉내
        gen.update(
            output="연결 확인 완료 (모의 응답)",
            usage_details={"input": 10, "output": 8},
        )
    root.update(output={"result": "ok"})
    trace_url = langfuse.get_trace_url()

# 3) 버퍼에 남은 기록을 서버로 보내기 (빠뜨리면 기록이 안 보일 수 있습니다)
langfuse.flush()
print("기록 전송 완료:", trace_url)
