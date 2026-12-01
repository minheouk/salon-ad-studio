"""모델 코드(nailshot, api_schema)를 불러올 수 있게 모델 폴더를 불러오기 경로에 넣는다.

모델 코드는 자기 폴더를 최상위로 보고 `from nailshot...`처럼 불러온다.
"""

import sys
from pathlib import Path

MODEL_DIR = Path(__file__).resolve().parents[2] / "model"

if str(MODEL_DIR) not in sys.path:
    sys.path.append(str(MODEL_DIR))
