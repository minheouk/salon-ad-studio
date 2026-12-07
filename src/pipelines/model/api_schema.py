"""
네일샷 모델 실험 서버(nail_server.py)의 입력·출력 형식.
서버를 켜면 http://localhost:8002/docs 에서 같은 내용을 볼 수 있어요.

이 형식은 모델팀 실험용이에요. 팀 API 가 아니에요.
팀 API 는 구글 시트 명세의 AI-01(/generate) · AI-02(/edit) · AI-03(/copy) 이고, 서빙팀이 구현해요
(src/pipelines/serving/). 시트와 이 파일이 다르면 시트가 기준이에요.
"""
from typing import List, Literal, Optional

from pydantic import BaseModel, Field

API_VERSION = "2.0"
Quality = Literal["fast", "normal", "high"]
QUALITY_TO_LEVEL = {"fast": 512, "normal": 768, "high": 1024}     # 서버 내부 품질 단계 (settings.yaml quality.*)
Effort = Literal["", "none", "minimal", "low", "medium", "high", "xhigh", "max"]     # "" = settings.yaml 값
NailLength = Literal["auto", "keep", "medium", "long", "extra_long"]    # auto = 인식 결과대로, keep = 손 사진 원래 길이
NailShape = Literal["auto", "almond", "oval", "round", "square", "squoval", "coffin", "stiletto"]

ErrorCode = Literal[
    "INVALID_REQUEST",      # 422 필수 항목 누락/형식 오류
    "HAND_NOT_FOUND",       # 400 nailhand 폴더에 장면 사진이 없음 (서버 설정 문제)
    "INVALID_IMAGE",        # 400 이미지가 아니거나 열 수 없음
    "FILE_TOO_LARGE",       # 413 10MB 초과
    "NO_NAILS_DETECTED",    # 422 업로드 사진에서 네일 디자인을 못 찾음
    "CONTENT_POLICY",       # 400 OpenAI 안전 필터에 걸림
    "UPSTREAM_BAD_REQUEST", # 400 OpenAI 가 요청을 거절
    "UPSTREAM_AUTH",        # 500 OpenAI API 키 문제 (서버 설정 문제)
    "NO_SCENE_REFERENCE",   # 500 장면에 보낼 참고 사진(동그란 사진 · 원본)이 없음
    "RATE_LIMITED",         # 429 OpenAI 사용량/요금 한도
    "UPSTREAM_TIMEOUT",     # 504 OpenAI 연결 실패/시간 초과
    "NOT_FOUND",            # 404
    "CANCELLED",            # 499 사용자가 중지함 (여러 장 수정에서 시작하지 않은 사진)
    "INTERNAL_ERROR",       # 500 그 밖의 서버 오류
]


# ------------------------------------------------------------------ 공통
class ErrorResponse(BaseModel):
    detail: str = Field(..., description="사용자에게 그대로 보여 줄 한국어 메시지", examples=["디자인 사진은 10MB 이하로 올려 주세요"])
    code: ErrorCode = Field(..., description="프로그램이 분기할 때 쓰는 오류 코드")
    errors: Optional[List[dict]] = Field(None, description="INVALID_REQUEST 일 때만: 어떤 항목이 틀렸는지")


class CostTotals(BaseModel):
    count: int = Field(..., description="만든 결과 수 (인식만 한 것은 제외)")
    usd: float = Field(..., description="달러 (인식 + 생성 합계)")
    krw: Optional[int] = Field(None, description="원화 대략값 (prices.json usd_krw 기준). 환율 미설정 시 null")


# ------------------------------------------------------------------ GET /api/health
class HealthResponse(BaseModel):
    ok: bool = True
    api_version: str = Field(API_VERSION)
    model: str = Field(..., description="이미지 생성 모델 (예: gpt-image-2). --fake 모드면 'fake'")
    complexity: Optional[Literal["low", "medium", "high"]] = Field(None, description="구상 강도. null = 모델 기본값")
    analysis_model: Optional[str] = Field(None, description="디자인 인식 모델. --fake 모드면 null")
    fake: bool = Field(..., description="true 면 OpenAI 를 부르지 않는 화면 확인 모드")
    show_cost: bool = Field(..., description="false 면 비용 정보를 응답에 넣지 않음 (server.hide_cost)")
    qualities: List[Quality] = Field(default_factory=lambda: ["fast", "normal", "high"])
    max_designs: int = Field(5, description="한 번에 올릴 수 있는 사진 수 (settings.yaml banner.max_designs)")
    scene_count: int = Field(0, description="nailhand 폴더의 장면 사진 수")
    max_sets: int = Field(12, description="세트 나누기(split_sets=on)로 한 번에 만드는 최대 장수 (settings.yaml sheet.max_sets)")
    analysis_effort: str = Field("", description="settings.yaml design_analysis.reasoning_effort (빈 값으로 보내면 이 값)")


# ------------------------------------------------------------------ GET /api/usage
class UsageResponse(BaseModel):
    today: CostTotals
    total: CostTotals
    usd_krw: Optional[float] = Field(None, description="원화 환산 환율")
    model: str
    complexity: Optional[str] = None


class InstagramPostResponse(BaseModel):
    caption: str
    hashtags: List[str]
    preview: bool = False


class Hand(BaseModel):
    id: str = Field(..., description="생성 요청의 hand 값으로 그대로 보내요", examples=["hand1_blue_front.jpg"])
    label: str = Field(..., examples=["hand1_blue_front"])
    url: str = Field(..., description="손 사진 주소 (GET 하면 이미지)", examples=["/hands/hand1_blue_front.jpg"])


# ------------------------------------------------------------------ 디자인 인식 결과
class DesignInfo(BaseModel):
    summary_ko: str = Field(..., description="인식한 디자인 한 줄 요약 (한국어)", examples=["투명 핑크 베이스에 은색 글리터"])
    has_nails: bool = Field(..., description="사진에서 손톱/네일 디자인을 찾았는지")
    confidence: float = Field(..., ge=0, le=1, description="인식 확신도 0~1")
    accent_nails: str = Field("", description="포인트 손톱 설명. 모두 같으면 빈 문자열")
    model: str = Field(..., description="인식에 쓴 모델")
    cached_result: bool = Field(False, description="true = 같은 사진의 이전 인식 결과 재사용 (인식 비용 0)")
    usd: Optional[float] = Field(None, description="이 인식에 든 비용. show_cost=false 면 null")
    suggested_hand: Optional[str] = Field(None, description="인식 모델이 이 디자인에 맞다고 고른 장면 사진 id. 못 고르면 null")
    hand_reason_ko: str = Field("", description="그 손을 고른 이유 (한국어)")
    nail_length: str = Field("", description="인식한 손톱 길이 short|medium|long|extra_long|unknown")
    nail_shape: str = Field("", description="인식한 손톱 모양")
    reasoning_effort: str = Field("", description="인식에 쓴 Reasoning effort. 빈 문자열 = 모델 기본값")
    scene_ko: str = Field("", description="바꿀 음료 색 · 배경 요약 (한국어)")
    hand_side: str = Field("", description="고른 손 사진이 왼손(left)인지 오른손(right)인지 양손(both)인지")
    fingers_ko: str = Field("", description="팁 세트일 때 손가락 배정 (예: '엄지=1번 · 검지=2번 ...'). 팁 번호는 줄의 왼쪽부터")


# ------------------------------------------------------------------ 생성 결과


# ------------------------------------------------------------------ SSE 이벤트 (POST /api/generate_stream)


# ------------------------------------------------------------------ 배너 (POST /api/banner_stream, SSE)
#  사진 -> (세트 나누기) -> 결과마다: 디자인 인식 + 장면 사진 고르기 -> 장면 사진에 입히기 (= 완성품)
#  결과 이벤트에는 item(0부터)이 붙어요. 결과끼리는 동시에 진행돼서 이벤트가 섞여 와요.
#  전체 진행률은 progress 이벤트(BannerProgressEvent) 하나만 보면 돼요.
BannerStep = Literal["analyzing", "applying"]


class BannerSetItem(BaseModel):
    item: int = Field(..., description="이후 item_* 이벤트의 item 번호")
    source: int = Field(..., description="몇 번째로 올린 사진에서 나온 세트인지 (0부터)")
    label: str = Field(..., description="예: '1번 사진 · 3세트 · 핑크 리본'")
    thumb: str = Field(..., description="잘라낸 세트 사진 (data URL)")
    is_set: bool = Field(True, description="true = 세트를 잘라낸 사진, false = 세트를 못 찾아 사진 전체")
    tip_images: List[str] = Field(default_factory=list, description="생성에 사용한 개별 네일 팁 이미지 (data URL). 다른 장면 추천에서 원본 모양을 유지하는 데 사용")
    tips_chart: Optional[str] = Field(None, description="팁을 하나씩 나눈 손가락 배정표 (왼쪽부터 엄지·검지·중지·약지·새끼, data URL). 못 나누면 null")


class BannerSetsEvent(BaseModel):
    """split_sets=on 일 때 맨 처음: 사진에서 찾은 세트 목록 (이 순서대로 item 0, 1, 2 ...)"""
    total: int
    dropped: int = Field(0, description="sheet.max_sets 를 넘어 만들지 않는 세트 수")
    items: List[BannerSetItem]


class BannerPriceSheetEvent(BaseModel):
    """추가 요청에 가격을 적었을 때 (세트 나누기 뒤): 원본 사진에 세트마다 가격 라벨을 넣은 사진"""
    source: int = Field(..., description="몇 번째로 올린 사진인지 (0부터)")
    image: str = Field(..., description="가격 라벨을 넣은 사진 (data URL)")
    prices: List[str] = Field(..., description="세트 순서대로 붙인 가격 (만원 단위, 예: '5.0')")
    sets: int = Field(..., description="그 사진에서 찾은 세트 수")


class BannerStageEvent(BaseModel):
    item: int
    step: BannerStep
    text: str


ProgressStage = Literal["splitting", "tips", "analyzing", "applying", "done"]


class BannerProgressEvent(BaseModel):
    """전체 진행률. 단계가 바뀌거나 숫자가 오를 때마다 와요 (생성 중에는 몇 초마다). 진행률은 줄어들지 않아요."""
    percent: int = Field(..., ge=0, le=100, description="전체 진행률 0~100")
    stage: ProgressStage = Field(..., description="splitting 세트 나누기 · tips 팁 나누기 · analyzing 디자인 인식 · "
                                                  "applying 장면 사진에 입히기 · done 끝")
    text: str = Field(..., description="화면에 그대로 띄울 한국어 문구", examples=["3/12장 완료 · 장면 사진에 네일 입히는 중"])
    done: int = Field(..., description="끝난 결과 수 (실패 포함). 세트 나누기 전에는 0")
    total: int = Field(..., description="만들 결과 수. 세트 나누기 전에는 0")


class BannerDesignEvent(BaseModel):
    item: int
    design: Optional[DesignInfo] = Field(None, description="인식 결과. 인식 끔/실패면 null")
    hand: Hand = Field(..., description="네일을 입힐 장면 사진")
    hand_auto: bool = Field(..., description="true = 인식 모델이 디자인을 보고 고름, false = 고르지 못해 순서대로 배정")
    hand_reason_ko: str = ""


class BannerPartialEvent(BaseModel):
    item: int
    phase: Literal["banner"]
    index: int
    image: str = Field(..., description="중간 그림 data URL (JPEG, 절반 크기)")


class BannerResultEvent(BaseModel):
    item: int
    image: str = Field(..., description="완성 사진 data URL")
    mime: Literal["image/jpeg", "image/png"]
    width: int
    height: int
    ms: int = Field(..., description="장면 사진 생성 시간(ms)")
    item_usd: Optional[float] = Field(None, description="이 결과 한 장에 든 비용 합계 (인식 + 동그란 사진 + 장면 사진)")


class BannerErrorEvent(BaseModel):
    item: int
    status: int
    code: ErrorCode
    message: str


class BannerDoneEvent(BaseModel):
    total: int
    ok: int
    failed: int
    usd: Optional[float] = Field(None, description="이번 요청 전체 비용")
    krw: Optional[float] = None
    today: Optional[CostTotals] = None
