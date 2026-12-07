# 모델팀 실험 환경 (Langfuse 기록 켜짐)
# 이미지에는 라이브러리만 넣습니다. 코드 · .env · data/ 는 실행할 때 레포를 통째로 마운트합니다.
# 레포 맨 위에서 빌드합니다:
#   docker build -f experiments/model-langfuse-docker/Dockerfile -t salon-model-lf .
FROM python:3.10-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONIOENCODING=utf-8 \
    PIP_NO_CACHE_DIR=1

# 가격표 한글 매장명용 폰트
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-noto-cjk \
    && rm -rf /var/lib/apt/lists/*

# -r ../../requirements.txt 경로가 맞도록 레포와 같은 폴더 구조로 복사합니다.
WORKDIR /build
COPY requirements.txt ./requirements.txt
COPY experiments/model-langfuse-docker/requirements.txt ./experiments/model-langfuse-docker/requirements.txt
RUN pip install -r experiments/model-langfuse-docker/requirements.txt

# 서버는 127.0.0.1 에만 열리므로 실행할 때 --network host 를 붙입니다 (README 참고).
WORKDIR /app
CMD ["python", "-m", "src.pipelines.serving.api.server", "--port", "8004"]
