"""실제 모델을 부르는 서빙 API 서버. 요청마다 OpenAI 비용이 든다.

실행 (저장소 루트에서): python -m src.pipelines.serving.api.server --port 8004
"""

import argparse

from src.pipelines.serving.api.generation import ModelGenerator
from src.pipelines.serving.api.model_loader import load_model
from src.pipelines.serving.common.http_api import serve


def main() -> None:
    parser = argparse.ArgumentParser(description="서빙 API 서버 (실제 모델)")
    parser.add_argument("--port", type=int, default=8004)
    parser.add_argument("--require-request-id", action="store_true", help="/generate·/edit에 requestId를 꼭 받는다. 웹 백엔드가 requestId를 보내는 버전을 배포한 뒤 켠다.")
    args = parser.parse_args()
    serve(ModelGenerator(load_model()), args.port, "서빙 API", args.require_request_id)


if __name__ == "__main__":
    main()
