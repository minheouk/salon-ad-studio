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
    port = parser.parse_args().port
    serve(ModelGenerator(load_model()), port, "서빙 API")


if __name__ == "__main__":
    main()
