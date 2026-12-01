# 서빙 API (실제 모델)

`src/pipelines/model/`의 모델을 불러 `/generate`, `/edit`, `/copy`를 처리하는 서버입니다.
요청·응답 형식, 오류, 시간 제한, 동시 요청 규칙은 [목업 README](../mock/README.md)와 같습니다. 목업과 다른 점만 여기에 적습니다.

> **요청마다 OpenAI 비용이 듭니다.** 세트 1개에 약 $0.19입니다(모델 README 기준). 화면만 확인할 때는 목업을 쓰세요.

## 준비와 실행

1. 저장소 맨 위에서 `pip install -r requirements.txt`
2. `.env`에 `OPENAI_API_KEY`
3. 장면 사진: 팀 VM은 `/opt/shared/data/nailshot/`, 내 PC는 `data/nailshot/`

```bash
python -m src.pipelines.serving.api.server --port 8004
```

키나 장면 사진이 없으면 서버가 켜지지 않고 이유를 알려 줍니다.

## 파일

| 파일 | 하는 일 |
|---|---|
| `server.py` | 서버 실행 |
| `model_loader.py` | `settings.yaml`을 읽어 모델을 한 번 준비 |
| `model_pipeline.py` | 모델 함수를 불러 생성·수정·문구를 처리하고 결과를 API 형식으로 바꿈 |
| `generation.py` | 요청 종류별로 처리하고 모델 오류를 API 오류로 바꿈 |
| `model_path.py` | 모델 폴더를 불러오기 경로에 추가 |

목업과 같이 쓰는 HTTP 처리·입력 검증·대기열·서명 URL은 `../common/`에 있습니다.

## 모델에서 쓰는 것

`BannerJob`, `result_edit.edit_image`, `instagram.write_post`, `OpenAIModel`, `uploads.read_design`, `price_text`, `api_schema.QUALITY_TO_LEVEL`.
실험용 화면과 서버(`nailshot/app.py`, `nail_server.py`)는 쓰지 않습니다.

## 가격표

웹은 첫 결과가 가격표가 아니면 결과를 버립니다. 그래서 이미지 비용을 쓰기 전에 확인합니다.

| 경우 | 응답 |
|---|---|
| 프롬프트에 가격이 없음 | `400 PRICE_REQUIRED` (`field: prompt`) |
| 가격이 적혀 있는데 모델이 읽지 못함 | `502 GENERATION_FAILED` |
| 적은 세트 수와 찾은 세트 수가 다름 | `400 INVALID_REQUEST` (`field: prompt`) |
| 세트를 찾지 못했거나 가격표를 그리지 못함 | `502 GENERATION_FAILED` (이미지 생성 전에 멈춤) |

- 일부 세트만 실패하면 성공한 네일팁만 돌려줍니다. 모두 실패하면 오류를 돌려줍니다.
- 가격표는 긴 변을 1800px로 줄입니다. `/copy`의 장당 10MB 한도를 넘지 않게 하기 위해서입니다.
- 가격표는 수정할 수 없습니다. `/edit`에 가격표를 보내면 모델을 부르지 않고 `400 PRICE_TABLE_NOT_EDITABLE`을 보냅니다.

## 그 밖의 오류

| 모델 오류 | 응답 |
|---|---|
| 사진을 열 수 없음, 네일을 찾지 못함 | `400 INVALID_IMAGE`, `400 NO_NAILS_DETECTED` (`field`: 사진 필드) |
| OpenAI 안전 필터 | `400 CONTENT_POLICY` (`field`: 프롬프트 필드, `/copy`는 `images`) |
| OpenAI 시간 초과·연결 실패 | `504 TIMEOUT` |
| 나머지 (사용량 한도, 키 오류 등) | `502 GENERATION_FAILED` (자세한 이유는 서버 창) |

## 시간과 비용

- `/generate`가 서버 상한을 넘으면 남은 세트를 시작하지 않습니다. 이미 보낸 OpenAI 호출은 끝까지 진행되어 비용이 나갈 수 있습니다.
- `/edit`·`/copy`는 OpenAI 호출 1번을 각각 240초·90초로 제한하고 자동 재시도를 하지 않습니다. 남은 시간이 이보다 짧으면 호출하지 않고 `504 TIMEOUT`을 보냅니다.
- 이미지 호출 자리는 생성 2개(`settings.yaml`의 `request.concurrency`), 수정 1개로 나눕니다. 생성 중에도 수정이 밀리지 않습니다.
- 고객 사진과 결과를 디스크에 남기지 않도록 모델의 `debug.save_images`를 끕니다. 비용 기록(`logs/`)은 남습니다.

## 확인이 필요한 것

- 실제 모델로 생성·수정·문구·PNG 다운로드 (VM)
- 시간 제한(1100·300·120초)과 OpenAI 속도 제한
- 팀 VM에서 가격표의 한글 매장명이 깨지지 않는지 (모델 코드의 글꼴 목록이 Windows 글꼴 중심)
- 웹 화면에서 가격표 수정 입력을 막았는지 (막지 않아도 서빙이 거절하지만, 사용자는 요청한 뒤에야 알게 됨)
