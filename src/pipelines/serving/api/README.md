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
웹 백엔드가 `requestId`를 보내는 버전을 배포했다고 알려 오면 `--require-request-id`를 붙여 실행합니다.

### 중지 요청(AI-04)에서 목업과 다른 점

- 대기 중인 요청은 시작하지 않고 바로 `504 TIMEOUT`으로 끝냅니다. 목업과 같습니다.
- 처리 중인 요청은 **이미 보낸 OpenAI 호출만 끝까지 가고, 다음 호출은 보내지 않습니다.** 원래 요청은 호출이 끝나길 기다리지 않고 바로 `504 TIMEOUT`으로 응답합니다.
  - `/generate`: 가격 읽기 뒤에 중지돼 있으면 이미지 작업을 시작하지 않습니다. 시작한 뒤에는 모델 `BannerJob.cancel_event`를 켜서 세트마다 단계 사이에서 멈춥니다.
  - 모델은 세트를 한꺼번에 시작하고 이미지 호출 자리(`slots`, 기본 2개)를 얻는 대로 호출합니다. 서빙은 작업마다 모델 복사본의 `slots`를 `StopAwareSlots`로 감싸, 자리를 기다리던 세트는 호출하지 않고 멈추게 합니다. 서버 상한 시간 초과(504)도 같습니다.
  - `/edit` 가격표: 매장 이름·가격 변경 판단(글 호출) 뒤에 중지돼 있으면 이미지 호출을 하지 않습니다. 네일팁 수정은 호출이 1번이라 시작 전에만 확인합니다.
- 모델 폴더는 고치지 않았습니다. 모델팀이 `slots`나 `cancel_event` 쓰는 방식을 바꾸면 서빙도 함께 고쳐야 합니다.

## 파일

| 파일 | 하는 일 |
|---|---|
| `server.py` | 서버 실행 |
| `model_loader.py` | `settings.yaml`을 읽어 모델을 한 번 준비 |
| `model_pipeline.py` | 모델 함수를 불러 생성·수정·문구를 처리하고 결과를 API 형식으로 바꿈 |
| `generation.py` | 요청 종류별로 처리하고 모델 오류를 API 오류로 바꿈 |
| `images.py` | 사진 읽기와 PNG 변환 |
| `price_table_image.py` | 가격표 만들기와 수정 (매장 이름·가격 다시 그리기) |
| `model_path.py` | 모델 폴더를 불러오기 경로에 추가 |

목업과 같이 쓰는 HTTP 처리·입력 검증·대기열·서명 URL은 `../common/`에 있습니다.

## 모델에서 쓰는 것

`BannerJob`(`add_price_sheet`를 바꿔 씀), `banner.open_upload`·`rotate_keep`, `price_sheet.price_sheet`, `result_edit.edit_image`, `instagram.write_post`, `OpenAIModel`(`read_prices`, `_luna_json`), `uploads.read_design`, `price_text`, `api_schema.QUALITY_TO_LEVEL`.
모델팀이 이 함수들의 입력·출력을 바꾸면 서빙도 함께 고쳐야 합니다.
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
- 가격표는 긴 변을 1600px로 줄입니다. `/edit`·`/copy`의 장당 10MB 한도를 넘지 않게 하기 위해서입니다.

### 가격표 수정

매장 이름과 가격은 바꿀 수 없고, 배경 등 다른 부분은 수정할 수 있습니다.

1. 생성할 때 글자를 넣기 전 사진과 배치 정보(가격·위치·매장 이름)를 가격표 PNG 안에 보이지 않게 넣습니다.
2. `/edit`에 가격표가 오면 요청이 매장 이름이나 가격을 바꾸려는 것인지 AI가 판단합니다. 그렇다면 이미지 모델을 부르지 않고 `400 PRICE_TABLE_NOT_EDITABLE`을 보냅니다.
3. 아니면 글자가 없는 사진만 이미지 모델로 고치고, 저장해 둔 매장 이름과 가격을 프로그램으로 다시 그립니다.

- 판단이 틀려도 글자는 저장된 값으로 그리므로 매장 이름과 가격은 바뀌지 않습니다.
- 이미지 모델이 네일팁을 움직이면 가격 배지 위치가 어긋날 수 있습니다.
- PNG를 다른 형식으로 바꾸거나 다시 저장하면 정보가 사라져 보통 이미지로 다룹니다. 그러면 글자를 지킬 수 없습니다.
- 정보에는 글자를 넣기 전 고객 사진이 들어 있습니다.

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
- 시간 제한(800·300·120초)과 OpenAI 속도 제한
- 팀 VM에서 가격표의 한글 매장명이 깨지지 않는지 (모델 코드의 글꼴 목록이 Windows 글꼴 중심)
- 가격표 배경을 수정했을 때 네일팁의 모양과 위치가 유지되는지
