"""서빙 목업 API 서버.

진짜 모델(GPT Image 2, GPT6 LUNA) 대신 정해진 형식의 가짜 결과를 돌려준다.
모델이 완성되기 전에도 서비스 개발이 화면을 만들 수 있게 하는 것이 목적이다.

실행 (저장소 루트에서): python -m src.pipelines.serving.mock.server --port 8004
"""

import argparse

from src.pipelines.serving.common.http_api import serve
from src.pipelines.serving.mock.generation import MockGenerator


def main() -> None:
    parser = argparse.ArgumentParser(description="서빙 목업 API 서버")
    parser.add_argument("--port", type=int, default=8004)
    serve(MockGenerator(), parser.parse_args().port, "목업 API")


if __name__ == "__main__":
    main()
