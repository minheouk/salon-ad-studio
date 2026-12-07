# Langfuse 연결 매뉴얼 (팀원용)

LLM 호출 기록(요청, 응답, 토큰, 걸린 시간, 이미지)을 팀 공용 Langfuse에 쌓는 방법입니다.
2026-12-07 기준으로 다음 세 가지를 Docker로 실행해 Langfuse Cloud에 기록되는 것까지 확인했습니다.

- 모의 요청
- OpenAI 실제 호출 (서비스와 같은 Responses API)
- 이미지 기록

## 0. 먼저 알아둘 것

- 우리 팀은 **Langfuse Cloud (`https://us.cloud.langfuse.com`)의 공용 프로젝트**를 씁니다.
- PM이 나눠 준 키는 이 Cloud 프로젝트 전용입니다. 로컬 도커로 띄운 Langfuse(`localhost:3000`)에 넣으면 **401(인증 실패)** 이 납니다. 각자 Langfuse 서버를 띄울 필요는 없습니다.
- 여기서 Docker는 **테스트 코드를 모두 같은 환경에서 돌리기 위한 용도**입니다. 패키지 버전을 `requirements.txt`에 고정해 두었으니 각자 빌드해도 같은 환경이 됩니다.
- 서비스가 OpenAI를 쓰므로 실제 호출 테스트도 OpenAI로 합니다.

## 1. 준비물

| 항목 | 받는 곳 |
|---|---|
| Docker Desktop | 설치 후 실행 중이어야 합니다 |
| uv | 5번(Docker 없이 Python으로 실행)에만 필요합니다. `pip install uv` 또는 [설치 안내](https://docs.astral.sh/uv/getting-started/installation/) |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | PM에게 받습니다 |
| `OPENAI_API_KEY`, `OPENAI_TEXT_MODEL` | `salon-ad-studio`의 `.env`에 있는 팀 값과 같습니다. 모의 요청만 할 때는 필요 없습니다 |

## 2. 폴더 구성

```
langfuse-integration-test/
├─ .env.example        ← 복사해서 .env 를 만듭니다
├─ mock_trace.py       ← LLM 없이 기록만 보내는 모의 요청 (무료)
├─ test_langfuse.py    ← OpenAI를 한 번 호출해서 자동 기록 확인
├─ multimodal_test.py  ← 테스트 이미지를 실어 이미지 기록 확인
├─ requirements.txt    ← 패키지 버전 고정
└─ Dockerfile
```

## 3. `.env` 만들기

```powershell
Copy-Item .env.example .env
```

`.env`를 열어 값을 채웁니다.

```
LANGFUSE_PUBLIC_KEY=pk-lf-...
LANGFUSE_SECRET_KEY=sk-lf-...
LANGFUSE_BASE_URL=https://us.cloud.langfuse.com
OPENAI_API_KEY=팀_키
OPENAI_TEXT_MODEL=서비스와_같은_모델
```

> `.env`는 절대 커밋하거나 채팅방에 올리지 않습니다. (`.gitignore`, `.dockerignore`에 이미 들어 있습니다)

## 4. 실행 (Docker, 권장)

이 폴더에서 PowerShell로 실행합니다.

**① 이미지 만들기 (처음 한 번, 코드가 바뀌면 다시)**

```powershell
docker build -t langfuse-check .
```

**② 모의 요청: 연결만 확인 (비용 없음). 대부분은 이것만 하면 됩니다**

```powershell
docker run --rm -v "${PWD}\.env:/app/.env:ro" langfuse-check
```

이렇게 나오면 성공입니다.

```
Langfuse 인증 성공
기록 전송 완료: https://us.cloud.langfuse.com/project/.../traces/...
```

**③ OpenAI 실제 호출 테스트 (팀 예산 사용, 한 번만)**

```powershell
docker run --rm -v "${PWD}\.env:/app/.env:ro" langfuse-check python test_langfuse.py
```

**④ 이미지 기록 테스트 (팀 예산 사용, 한 번만)**

```powershell
docker run --rm -v "${PWD}\.env:/app/.env:ro" langfuse-check python multimodal_test.py
```

> ③, ④는 팀 OpenAI 예산(총 30달러)을 씁니다. 한 번 호출에 드는 비용은 아주 작지만 반복 실행하지 마세요.
>
> `--env-file .env`는 쓰지 마세요. 값에 따옴표가 있으면 따옴표까지 그대로 넘어가서 주소가 깨집니다. 위처럼 파일을 마운트하면 안전합니다.

## 5. 실행 (Docker 없이 Python으로)

Python 3.10~3.12를 쓰세요. 3.15처럼 너무 새 버전은 패키지 설치가 실패할 수 있습니다.

```powershell
uv venv .venv --python 3.10
```

```powershell
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
```

```powershell
.venv\Scripts\python.exe mock_trace.py
```

## 6. 기록 확인

1. 실행 결과에 나온 `기록 전송 완료:` 링크를 엽니다. (Langfuse 로그인 필요, 팀 프로젝트 초대는 PM에게 요청)
2. 또는 Langfuse 웹 → 왼쪽 메뉴 **Tracing**에서 최신 기록을 봅니다.
3. 모의 요청이면 `mock-request` 아래에 `mock-llm-call`(토큰 10/8)이 보입니다.
4. OpenAI 테스트면 `openai-test` 아래에 `OpenAI-generation`이 입력, 출력, 토큰과 함께 보입니다.
5. 이미지 테스트면 `multimodal-test`와 그 아래 `OpenAI-generation`의 Input 칸에 빨강/파랑 사각형이 보입니다.

기록이 화면에 뜨기까지 수십 초 걸릴 수 있습니다.

> 인터넷에 "Docker로 띄운 Langfuse에서 이미지가 안 보이면 `docker-compose.yml`을 고치라"는 글이 있습니다. 그건 Langfuse를 직접 띄운 경우(MinIO 저장소) 이야기입니다. 우리는 Cloud를 쓰고 이미지는 Langfuse의 AWS 저장소에 올라가므로 해당이 없습니다.

## 7. 우리 코드에 붙이는 법

OpenAI를 부르는 파일에서 import 한 줄만 바꾸면 **그 클라이언트의 모든 호출이 자동으로 기록**됩니다. 호출 코드(`client.responses.create(...)`)는 그대로 둡니다.

```python
# 전: from openai import OpenAI
from langfuse.openai import OpenAI

client = OpenAI()
```

`.env`에 Langfuse 키 3개가 있어야 합니다. 여러 단계를 하나로 묶어 보고 싶으면 함수에 `@observe()`를 붙입니다.

```python
from langfuse import observe

@observe()
def make_ad_copy(salon_info: str) -> str:
    ...  # 안의 OpenAI 호출들이 이 함수 아래로 묶여서 기록됩니다
```

짧게 돌고 끝나는 스크립트는 마지막에 꼭 `langfuse.flush()`를 호출합니다. 빠뜨리면 기록이 전송되기 전에 프로그램이 끝날 수 있습니다.

```python
from langfuse import get_client
get_client().flush()
```

> **기록되는 데이터:** 이렇게 붙이면 그 클라이언트의 모든 호출 입력과 출력이 Langfuse Cloud(미국 서버)로 전송됩니다. 서비스에서는 고객이 올린 네일 사진, 매장 이름, 가격도 함께 올라가므로, 실제 서비스에 연동하기 전에 어떤 데이터까지 기록할지 팀에서 먼저 정합니다.
>
> 서비스 코드에 실제로 붙이려면 루트 `requirements.txt`에 `langfuse`를 추가해야 합니다. 이 파일은 공용이므로 PM 승인이 필요합니다.

## 8. 자주 나는 문제

| 증상 | 원인과 해결 |
|---|---|
| `Langfuse 인증 실패` / 401 | 키와 `LANGFUSE_BASE_URL`이 서로 맞지 않습니다. 팀 키는 `https://us.cloud.langfuse.com`과 함께 써야 합니다 |
| `Request URL is missing an 'http://' or 'https://' protocol` | `--env-file`로 실행해서 따옴표가 섞였습니다. 4번의 `-v` 방식으로 실행하세요 |
| 실행은 성공했는데 기록이 안 보임 | `flush()` 누락이거나 반영 지연입니다. 30초쯤 기다린 뒤 새로고침하세요 |
| `OPENAI_API_KEY가 없습니다` / `OPENAI_TEXT_MODEL가 없습니다` | `.env`에 값을 넣으세요 (1번 표 참고) |
| 코드를 받았는데 예전처럼 동작함 | 이미지를 다시 빌드하세요 (`docker build -t langfuse-check .`) |
| `pip install` 실패 | Python 버전이 너무 새 것일 수 있습니다. 3.10으로 venv를 만드세요 |
| 토큰 표에서 `total`이 실제의 2배로 보임 | Langfuse가 OpenAI Responses API의 토큰 이름(`input_tokens`, `output_tokens`, `total_tokens`)을 모두 더해서 생기는 표시 문제입니다. 실제 사용량은 `total_tokens` 값을 보세요 |
