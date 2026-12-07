FROM python:3.10-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONIOENCODING=utf-8 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY mock_trace.py test_langfuse.py multimodal_test.py ./

# 키는 이미지에 넣지 않고, 실행할 때 .env 파일을 /app/.env 로 마운트합니다.
# (--env-file 은 값의 따옴표를 그대로 넘겨 주소가 깨지므로 쓰지 않습니다)
# 기본은 모의 요청. OpenAI 테스트는 마지막에 python test_langfuse.py 를 붙입니다.
CMD ["python", "mock_trace.py"]
