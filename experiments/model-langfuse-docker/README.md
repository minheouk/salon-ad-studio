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

## 4. 서버에 요청 보내기

모델 코드는 혼자 실행되지 않고 서버가 불러 씁니다. 서버를 켠 상태에서 **다른 터미널**을 열고 아래 요청을 보내면, 그 안의 OpenAI 호출이 Langfuse에 기록됩니다. 스크립트를 따로 만들 필요는 없습니다.

- 팀 VM(Linux) 터미널에서 보냅니다. Windows 명령줄에서 보내면 매장명 같은 한글 필드가 깨져서 들어갑니다.
- `PORT`는 3번에서 서버를 켠 자기 포트로 바꿉니다.
- 사진 경로는 요청을 보내는 터미널의 현재 폴더 기준입니다.

> **비용:** 실제 OpenAI를 부릅니다. `/generate`는 사진 속 세트마다 약 0.25달러입니다(6세트 1회 약 1.63달러, 12/03 실측). `/edit`는 이미지 호출 1번, `/copy`는 글자 호출만 해서 훨씬 쌉니다. 팀 예산은 총 30달러이므로 반복해서 보내기 전에 예상 비용을 먼저 공유하세요.

**① 광고 이미지 생성 (`/generate`)**

```bash
PORT=800N   # 자기 API 포트
curl -X POST http://127.0.0.1:$PORT/generate \
  -F "shop=오라네일" \
  -F "instagramId=ora_nail" \
  -F "businessHours=화~일 11:00–20:00 / 월 휴무" \
  -F "booking=https://example.com/reserve" \
  -F "prompt=겨울 분위기의 12월 이달의 아트를 만들어 주세요. 모든 세트 39,000원입니다." \
  -F "images=@nail-photo.jpg"
```

- `images`: 네일팁 사진 1장(JPG 또는 PNG, 10MB 이하)
- `prompt`: 1~200자, **가격이 꼭 들어가야 합니다**(없으면 `400 PRICE_REQUIRED`)
- 응답이 오기까지 몇 분 걸립니다(서버 상한 800초).

응답의 `results`에 결과 주소가 들어 있습니다. 첫 번째가 가격표, 나머지가 네일팁 이미지입니다.

```json
{"results": [{"type": "price_table", "url": "/api/results/3f2a.../1?expires=...&signature=..."}, ...]}
```

**② 결과 이미지 내려받기**

`url` 값을 그대로 붙입니다. 주소에 `&`가 있으니 꼭 따옴표로 감쌉니다. 24시간 동안 받을 수 있습니다.

```bash
curl -o price-table.png "http://127.0.0.1:$PORT/api/results/3f2a.../1?expires=...&signature=..."
curl -o nail-02.png "http://127.0.0.1:$PORT/api/results/3f2a.../2?expires=...&signature=..."
```

**③ 이미지 수정 (`/edit`)**

내려받은 이미지 1장을 보냅니다. `commonPrompt`(공통 지시)와 `imagePrompt`(이 이미지만) 중 하나 이상을 적습니다. 가격표는 `imagePrompt`만 보내고, 매장 이름과 가격은 바꿀 수 없습니다.

```bash
curl -X POST http://127.0.0.1:$PORT/edit \
  -F "image=@nail-02.png;type=image/png" \
  -F "imagePrompt=손톱 글리터를 더 반짝이게 해 주세요."
```

응답의 `result.url`로 ②처럼 수정본을 내려받습니다.

**④ 게시글 문구 (`/copy`)**

게시할 이미지를 순서대로 1~13장 보냅니다.

```bash
curl -X POST http://127.0.0.1:$PORT/copy \
  -F "shop=오라네일" \
  -F "instagramId=ora_nail" \
  -F "businessHours=화~일 11:00–20:00 / 월 휴무" \
  -F "booking=https://example.com/reserve" \
  -F "images=@price-table.png;type=image/png" \
  -F "images=@nail-02.png;type=image/png"
```

응답의 `caption`(본문)과 `hashtags`를 확인합니다.

요청 필드와 오류 코드 전체는 `src/pipelines/serving/mock/README.md`에 있습니다.

## 5. 기록 확인

Langfuse 웹(`https://us.cloud.langfuse.com`) → 왼쪽 메뉴 **Tracing**에서 최신 기록을 봅니다. 팀 프로젝트 초대는 PM에게 요청합니다.
`OpenAI-generation`, `OpenAI-image-edit` 항목에 모델, 토큰, 걸린 시간이 보이고 Input과 Output은 `[기록 안 함]`이면 정상입니다. 실패한 호출은 빨간 `ERROR`로 표시되고 오류 메시지가 남습니다.
기록이 화면에 뜨기까지 수십 초 걸릴 수 있습니다.
