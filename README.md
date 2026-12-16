# salon-ad-studio

**원컷 네일(OneCut Nail)**: 네일샵이 네일팁 사진 한 장으로 인스타그램 **'이달의 아트' 게시물을 만들고 올릴 수 있게** 돕는 생성형 AI 서비스입니다.

> 코드잇 스프린트 AI 고급 프로젝트 (2026.11.19 ~ 2026.12.18)

## 목차

- [프로젝트 소개](#프로젝트-소개)
- [팀원](#팀원)
- [일정](#일정)
- [빠른 시작](#빠른-시작)
- [폴더 구조](#폴더-구조)
- [협업 규칙](#협업-규칙)
- [동작 방식](#동작-방식)
- [결과](#결과)
- [보고서와 협업일지](#보고서와-협업일지)

## 프로젝트 소개

| 항목 | 내용 |
|---|---|
| 서비스 이름 | 원컷 네일 (OneCut Nail) |
| 사용자 | 네일숍을 운영하는 소상공인 |
| 해결하려는 문제 | 매달 '이달의 아트' 게시물을 만들 때 디자인별 가격 표시와 게시글 작성에 손이 많이 감 |
| 서비스 기능 | 네일팁 사진에 디자인별 가격 표시, 게시글·해시태그 작성, 인스타그램 게시 |
| 결과물 | 인스타그램 '이달의 아트' 게시물 (가격표 이미지, 디자인별 이미지, 게시글, 해시태그) |

## 팀원

| 이름 | 역할 | 담당 | GitHub |
|---|---|---|---|
| 김민혁 | PM | 기획, 일정·협업 관리, PR 검수 및 수정, 발표 | [@minheouk](https://github.com/minheouk) |
| 이재웅 | 모델 개발 | 생성 모델 선정, 생성 파이프라인, 성능 평가 | [@mitguchin](https://github.com/mitguchin) |
| 서정철 | 모델 개발 | 생성 모델 선정, 생성 파이프라인, 성능 평가 | [@SeoJungCheol](https://github.com/SeoJungCheol) |
| 김연주 | 모델 서빙 | 서빙 전략, 추론 속도·메모리 최적화 | [@aiengineeung-del](https://github.com/aiengineeung-del) |
| 김시현 | 모델 서빙 | 서빙 전략, 추론 속도·메모리 최적화 | [@dypower1559-cell](https://github.com/dypower1559-cell) |
| 김도영 | 서비스 개발 | 화면 구현, 백엔드 로직 | [@diokim17](https://github.com/diokim17) |

## 일정

| 시작 | 종료 |
|---|---|
| 2026.11.19 (목) | 2026.12.18 (금) |

## 빠른 시작

Python 3.10 기준입니다. 이미지와 문구는 OpenAI API로 만들기 때문에 **서비스를 실행할 때 GPU와 PyTorch는 필요 없습니다.**

```bash
git clone https://github.com/minheouk/salon-ad-studio.git
cd salon-ad-studio
python3.10 -m venv .venv
source .venv/bin/activate                    # Windows(Git Bash): source .venv/Scripts/activate
python -m pip install -r requirements.txt
```

GPU로 직접 모델을 실험할 때만 PyTorch를 CUDA 빌드로 따로 설치합니다.

```bash
python -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128
python -c "import torch; print(torch.cuda.is_available())"   # True 가 나오면 정상
```

`.env.example`을 복사해서 `.env`를 만들고 값을 채웁니다. 키는 디스코드 팀 채널에서 받습니다.

```bash
cp .env.example .env
```

### 서비스 실행 방법

AI 서버와 웹 서버를 **각각 다른 터미널**에서 켭니다. 명령은 모두 레포 맨 위 폴더에서 실행합니다.

**1. `.env` 채우기**

| 값 | 언제 필요한가 |
|---|---|
| `SUPABASE_DB_URL`, `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY` | 웹 서버 실행과 로그인 (필수) |
| `AI_BASE_URL` | 웹 서버가 부를 AI 서버 주소. 아래 예시대로면 `http://127.0.0.1:8004`. 비워 두면 AI 서버 없이 예시 이미지를 보여 줍니다. |
| `OPENAI_API_KEY` | 실제 모델로 생성할 때 |
| `INSTAGRAM_*` | 인스타그램 계정 연결과 게시 |
| `RESEND_API_KEY`, `ONECUT_RETENTION_FROM` | 채팅 만료 안내 메일 |

**2. AI 서버 켜기** (둘 중 하나)

```bash
# 목업: 정해진 예시 결과를 돌려줍니다. 비용이 들지 않습니다.
python -m src.pipelines.serving.mock.server --port 8004

# 실제 모델: 요청마다 OpenAI 비용이 듭니다.
python -m src.pipelines.serving.api.server --port 8004
```

실제 모델을 쓰려면 `OPENAI_API_KEY`와 장면 사진이 필요합니다. 장면 사진은 레포에 없으며, 팀 디스코드에서 받아 `data/nailshot/`에 둡니다.

**3. 웹 서버 켜기**

웹 서버는 `.env`를 직접 읽지 않으므로, 먼저 환경 변수로 불러옵니다. (Windows는 Git Bash에서 실행)

```bash
set -a; source ./.env; set +a
python -m src.pipelines.service.backend.web --port 8509
```

브라우저에서 <http://127.0.0.1:8509/>를 엽니다.

자세한 설정은 [서비스](src/pipelines/service/README.md), [서빙 API](src/pipelines/serving/api/README.md), [목업 API](src/pipelines/serving/mock/README.md), [모델](src/pipelines/model/README.md) 안내에 있습니다.

### 팀 VM에서 작업하기

팀 VM(NVIDIA L4)에 접속하는 방법과 함께 쓰는 규칙은 [VM 접속 가이드](docs/vm_member_guide.md)에 있습니다.
VM 관리자는 [VM 세팅 가이드](docs/vm_admin_setup.md)를 봅니다.

> VM의 IP 주소와 계정 이름은 이 공개 레포에 적지 않습니다. 디스코드 팀 채널에서 확인하세요.

## 폴더 구조

```
salon-ad-studio/
├── README.md                이 문서
├── requirements.txt         직접 쓰는 패키지만
├── configs/                 모델·프롬프트·실험 설정
├── assets/fonts/            광고에 쓰는 한글 폰트 (상업적 사용 가능한 것만)
├── eval/                    고정 평가 입력 세트
├── experiments/             실험 기록 (결과 요약과 비교 이미지)
├── notebooks/               실험용 노트북
├── scripts/                 실행 스크립트
├── docs/                    📋 PM: 기획, 회의록, 평가, 보고서, 의사결정, 협업일지 링크, VM 가이드
│   └── agent_rules/         AI 코딩 도구가 지켜야 할 팀 공통 규칙과 변경 내역
├── src/
│   ├── common/              🔒 공용 계약 (역할 사이에 주고받는 데이터 형식, 설정). 변경 시 PM 승인
│   └── pipelines/
│       ├── model/           🎨 모델 개발: 이미지 생성, 광고 문구, 파인튜닝, 평가, 문구·로고 합성
│       ├── serving/         ⚡ 모델 서빙: 추론 API, 최적화, 목업 API
│       └── service/         🖥️ 서비스 개발: 화면, 백엔드
└── tests/                   역할별 테스트
```

`data/`, `outputs/`, `logs/`, `.env`는 커밋하지 않습니다.

## 협업 규칙

자세한 규칙은 [팀 공통 규칙](docs/agent_rules/base_rules.md)에 있습니다.

`AGENTS.md`(Codex)와 `CLAUDE.md`(Claude Code)는 각자 로컬에서 관리하며 커밋하지 않습니다.
clone한 뒤 [AI 코딩 도구 규칙 안내](docs/agent_rules/README.md)를 따라 공통 규칙을 복사해서 쓰세요.

### 브랜치

```
main   ← 제출·발표용. PM만 merge (dev에서만)
 └ dev ← 통합 테스트 (기본 브랜치)
    ├ feat/<역할>-<작업>   기능 개발 → dev로 PR
    ├ fix/<역할>-<작업>    버그 수정 → dev로 PR
    ├ docs/<주제>          문서 → dev로 PR
    └ exp/<역할>-<주제>    자유 실험 (merge 안 해도 됨, 결과는 experiments/에 기록)
```

`<역할>`은 `model`, `serving`, `service`, `pm` 중 하나입니다.

### PR 리뷰와 merge

| PR | 승인 | merge |
|---|---|---|
| 모델 개발, 모델 서빙 작업 | 같은 역할 팀원 1명 | 작성자 |
| 서비스 개발 작업 | PM | 작성자 |
| PM의 문서 작업 | 팀원 누구나 1명 | PM |
| 회의록만 바꾼 PR (`docs/meetings/*.md` 추가·수정) | 자동 승인 (GitHub Actions) | 작성자 |
| "PM 확인 필요"가 체크된 PR | PM | PM |
| `dev` → `main` | — | PM만 |

- **회의록**은 디스코드에서 팀원 검수를 먼저 받고 올립니다. PR 본문에 "디스코드 검수 완료"라고 적어 주세요.
  회의록 PR에 다른 파일을 함께 넣거나 회의록을 지우거나 옮기면 자동 승인이 되지 않습니다.

- **본인 작업은 본인 GitHub 계정으로 PR**을 올립니다. PR과 커밋 기록이 개인 기여의 근거가 됩니다.
- 리뷰어는 세 가지만 확인합니다. **돌아가는가, 들어가면 안 되는 것(키·데이터·결과물)이 없는가, 자기 역할의 폴더 안에서 바꿨는가.**
- 리뷰 요청을 받으면 반나절 안에 확인해 주세요.

### 커밋

- 메시지는 접두사 + 한국어 요약입니다. 예: `feat: 배경 이미지 생성 파이프라인 추가`
- 접두사: `feat:` `fix:` `docs:` `exp:` `chore:`
- 처음 커밋하기 전에 `git config user.name`과 `user.email`이 본인 것인지 확인합니다.

### 커밋하기 전에

```bash
ruff check .                  # 함수 복잡도 검사
python -m pytest -q tests     # 테스트
```

- 노트북은 출력을 지우고 커밋합니다.
- API 키, 데이터, 생성 결과물, 모델 가중치는 커밋하지 않습니다. 이 레포는 공개 레포입니다.

## 동작 방식

```mermaid
flowchart LR
    U[브라우저] --> W[웹 백엔드]
    W --> S[AI 서버]
    S --> O[OpenAI API]
    W --> D[(Supabase)]
    W --> I[인스타그램<br/>Meta API]
```

1. **로그인**: Supabase Auth의 이메일 인증으로 가입하고 로그인합니다.
2. **광고 생성**: 네일팁 사진 1장과 가격, 매장 정보를 받습니다.
   1. 사진에서 팁 5개씩을 한 세트로 나누고, 글로 적은 가격을 읽습니다. 적은 세트 수와 찾은 세트 수가 다르면 이미지를 만들기 전에 멈춥니다.
   2. 세트마다 디자인을 인식하고 어울리는 장면 사진을 고릅니다.
   3. 참조용 손에 팁을 먼저 입힌 뒤, 장면 사진의 손톱에 디자인을 입히고 배경과 소품 색을 맞춥니다.
   4. 원본 사진에 매장 이름과 세트별 가격을 넣어 가격표를 만듭니다. 글자는 AI가 아니라 프로그램이 그립니다.
3. **결과 수정**: 고른 이미지를 "배경을 더 밝게"처럼 말로 수정합니다. 가격표의 매장 이름과 가격은 바꿀 수 없습니다.
4. **게시글 작성**: 고른 이미지와 매장 정보로 게시글과 해시태그를 씁니다.
5. **인스타그램 게시**: 연결한 계정에 고른 순서대로 올립니다. 게시글에는 AI로 만든 이미지라는 안내문이 들어갑니다.

한 번에 가격표 1장과 착용 샷 최대 12장을 만듭니다. 채팅과 이미지는 마지막 수정 후 120시간이 지나면 삭제됩니다.

| 구분 | 사용 기술 |
|---|---|
| 이미지 생성·수정 | `gpt-image-2` |
| 세트·디자인 인식, 가격 읽기, 게시글 작성 | `gpt-6-luna` |
| 이미지 처리 | OpenCV, Pillow |
| AI 서버, 웹 백엔드 | Python (표준 라이브러리 HTTP 서버) |
| 화면 | HTML, CSS, JavaScript |
| 데이터와 로그인 | Supabase (Postgres, Auth) |
| 외부 연동 | Meta(인스타그램) API, Resend(메일) |

## 결과

서비스로 만든 게시물은 팀 테스트 계정 [@spai.nail](https://www.instagram.com/spai.nail/)에서 볼 수 있습니다.
정확도, 생성 시간, 비용 측정 결과는 [최종 보고서](#보고서와-협업일지) 5장에 있습니다.

## 보고서와 협업일지

| 항목 | 링크 |
|---|---|
| 최종 보고서 (PDF) | [원컷 네일 최종 보고서](https://drive.google.com/file/d/1KFzVv8rJN9TZhzCQv9wAGgdXGSQW4ELb/view?usp=drive_link) |
| 팀원별 협업일지 | [구글 스프레드시트](https://docs.google.com/spreadsheets/d/1Gq1RQk4qV6kTQ1wXB9Nm6bv7rmOhzlI-mEImGI363m8/edit?gid=1495769946#gid=1495769946) |
