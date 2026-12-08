# 모델팀 Langfuse 실험 환경 (Docker)

모델팀 실험에서만 OpenAI 호출을 팀 Langfuse(Cloud, 미국 서버)에 기록하는 환경입니다.
실제 서비스와 서빙에는 Langfuse를 넣지 않습니다.

## 어떻게 나뉘나요

`OpenAIModel`이 OpenAI 클라이언트를 만드는 한 곳(`src/pipelines/model/nailshot/openai_model.py`)에서 분기합니다.

| 환경 | `langfuse` 패키지 | 결과 |
|---|---|---|
| 이 도커 이미지 (모델팀) | 설치됨 | 호출이 Langfuse에 기록됨 |
| 서비스 · 서빙 (루트 `requirements.txt`) | 없음 | 기존 `openai` 그대로, 기록 안 됨 |

`.env`에 Langfuse 키가 있어도 패키지가 없으면 기록되지 않습니다. 그래서 루트 `requirements.txt`에는 `langfuse`를 넣지 않습니다.

**기록 범위 (팀 결정):** 모델 이름, 토큰, 걸린 시간, 오류만 남깁니다. 프롬프트, 사진, 답변 내용은 `[기록 안 함]`으로 지워서 보냅니다. 실험 사진에 실제 매장 사진이 섞여 있기 때문입니다.

**기록되는 호출:**

| 호출 | Langfuse 이름 | 기록 방식 |
|---|---|---|
| `responses.create` (luna 인식, 문구) | `OpenAI-generation` | `langfuse.openai`가 자동 기록 |
| `images.edit` (장면 생성, 가이드, 자동 검수 다시 그리기, 결과 수정) | `OpenAI-image-edit` | Langfuse가 지원하지 않아 `OpenAIModel._edit_once`에서 직접 기록 |

이미지 호출에는 모델, 입력/출력 토큰, 걸린 시간, 오류 메시지가 남습니다. 비용은 Langfuse가 모델 가격표로 계산합니다.

## 폴더 구성

```
experiments/model-langfuse-docker/
├─ Dockerfile                    ← 라이브러리만 담은 이미지 (코드는 실행할 때 마운트)
├─ Dockerfile.dockerignore       ← 빌드할 때 requirements 두 개만 보냄 (.env, data/ 제외)
├─ requirements.txt              ← 루트 requirements.txt + langfuse==4.18.0
└─ openai_model_langfuse.patch   ← openai_model.py 분기 코드 (모델팀이 적용)
```

## 1. 준비

1. Docker Desktop을 실행해 둡니다.
2. 레포 맨 위 `.env`에 아래 값이 있는지 확인합니다. Langfuse 키는 PM에게 받습니다.
   ```
   OPENAI_API_KEY=...
   LANGFUSE_PUBLIC_KEY=pk-lf-...
   LANGFUSE_SECRET_KEY=sk-lf-...
   LANGFUSE_BASE_URL=https://us.cloud.langfuse.com
   ```
3. 분기 코드가 들어갔는지 확인합니다. `openai_model.py`에 `_openai_client`가 없으면 아직 적용 전입니다.
   ```powershell
   git apply experiments/model-langfuse-docker/openai_model_langfuse.patch
   ```

## 2. 이미지 만들기 (처음 한 번, requirements가 바뀌면 다시)

레포 맨 위에서 실행합니다.

```powershell
docker build -f experiments/model-langfuse-docker/Dockerfile -t salon-model-lf .
```

코드는 이미지에 넣지 않으므로 코드를 고친 뒤에는 다시 빌드할 필요가 없습니다.

## 3. 실행

레포 맨 위에서 실행합니다. 레포 전체를 `/app`에 마운트하므로 `.env`, `data/`, 결과 `outputs/`가 그대로 쓰입니다.

**서빙 API 서버**

`<내 API 포트>`에는 `docs/vm_member_guide.md`의 포트 표에 있는 **자기 API 포트**(`800N`)를 적습니다. 다른 사람 포트나 팀 데모 포트 `8000`은 쓰지 않습니다.

```powershell
docker run --rm --network host -v "${PWD}:/app" salon-model-lf python -m src.pipelines.serving.api.server --port <내 API 포트>
```

> `--port`를 빼면 서버 기본값 `8004`(서빙 담당 개인 포트)로 열리므로 꼭 적어 주세요.

서버는 `127.0.0.1`에만 열리므로 `--network host`가 필요합니다.

**직접 만든 실험 스크립트 실행**

지금 레포에서 혼자 실행되는 것은 위 서버뿐입니다. 모델 코드(`src/pipelines/model/`)는 서버가 불러 쓰는 코드라 따로 실행하지 않습니다.
모델팀이 실험용 파이썬 파일을 새로 만들었을 때 아래처럼 실행합니다. 경로는 **레포 맨 위 기준**으로 적습니다(레포가 컨테이너의 `/app`에 그대로 마운트됩니다).

```powershell
# 예: 레포에 experiments/model-test/run_scene.py 를 만든 경우
docker run --rm -it -v "${PWD}:/app" salon-model-lf python experiments/model-test/run_scene.py
```

스크립트에서 `from nailshot...`으로 모델 코드를 쓰려면 맨 위에 import 경로를 먼저 넣어야 합니다.

```python
import sys
sys.path.insert(0, "src/pipelines/model")

from nailshot.openai_model import OpenAIModel
```

짧게 돌고 끝나는 스크립트는 끝날 때 Langfuse 기록을 보내야 화면에 남습니다.

```python
from langfuse import get_client
get_client().flush()
```

> 실제 OpenAI를 부르는 실행은 팀 예산(총 30달러)을 씁니다. 반복이나 배치로 돌리기 전에 예상 비용을 먼저 공유하세요.

## 4. 기록 확인

Langfuse 웹(`https://us.cloud.langfuse.com`) → 왼쪽 메뉴 **Tracing**에서 최신 기록을 봅니다. 팀 프로젝트 초대는 PM에게 요청합니다.
`OpenAI-generation`, `OpenAI-image-edit` 항목에 모델, 토큰, 걸린 시간이 보이고 Input과 Output은 `[기록 안 함]`이면 정상입니다. 실패한 호출은 빨간 `ERROR`로 표시되고 오류 메시지가 남습니다.
기록이 화면에 뜨기까지 수십 초 걸릴 수 있습니다.
