"""경로 · 설정(settings.yaml · .env) · 공통 상수 · 사용자에게 보여 줄 오류."""
import copy
import os
import sys
from datetime import datetime

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))     # src/pipelines/model (nail_server.py 가 있는 곳)
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(ROOT)))   # 레포 맨 위 (.env · data/ · outputs/ · logs/)

# 사진은 레포에 커밋하지 않아요: 팀 VM 은 /opt/shared/data, 내 PC 는 레포의 data/ 에서 읽어요
DATA_DIR = "/opt/shared/data" if os.path.isdir("/opt/shared/data") else os.path.join(REPO_ROOT, "data")
NAILHAND = os.path.join(DATA_DIR, "nailshot", "nailhand")     # 장면 사진: nailhand/<분위기(키워드)>/<사진>
GUIDE_DIR = os.path.join(DATA_DIR, "nailshot", "reference")   # 참조용 손 사진 (거울 잡은 손)
# 손 정보 JSON (사진이 아니라 설정) 은 레포에 있어요
NAILHAND_INFO = os.path.join(ROOT, "hand_info", "nailhand")
GUIDE_INFO = os.path.join(ROOT, "hand_info", "reference")

WEB = os.path.join(ROOT, "web")
NO_CACHE = {"Cache-Control": "no-cache, no-store, must-revalidate"}   # 브라우저가 예전 화면을 쓰지 않게
PRICES_FILE = os.path.join(ROOT, "prices.json")
USAGE_LOG = os.path.join(REPO_ROOT, "logs", "nailshot_usage_log.csv")
OUTPUTS_DIR = os.path.join(REPO_ROOT, "outputs", "nailshot")
SETTINGS_FILE = os.path.join(ROOT, "settings.yaml")
MAX_UPLOAD = 10 * 1024 * 1024
EXTS = (".jpg", ".jpeg", ".png", ".webp")
QUALITY = {512: "low", 640: "medium", 768: "medium", 1024: "high"}   # settings.yaml 의 quality 로 바뀌어요
COMPLEXITY = ("low", "medium", "high")
QUALITIES = ("low", "medium", "high", "xhigh", "max", "auto")
REASONING = ("none", "minimal", "low", "medium", "high", "xhigh", "max")
OUTPUT_RATIO = (4, 5)      # 결과 사진 비율 (가로:세로)

DEFAULTS = {
    "openai": {"model": "gpt-image-1.5", "complexity": "", "input_fidelity": "auto"},
    "quality": {"fast": "low", "normal": "medium", "high": "high"},
    "request": {"design_max_size": 1024, "concurrency": 2, "timeout_sec": 240,
                "partial_images": 2, "canvas_long_side": 1024, "api_output_format": "webp"},
    "server": {"port": 8000, "hide_cost": False, "result_format": "jpeg", "api_docs": True},
    "debug": {"save_images": True},
    "design_analysis": {"model": "gpt-5.4-mini", "reasoning_effort": "low"},
    "banner": {"max_designs": 5, "guide_quality": "medium", "original_ratio": 70, "natural_level": 50,
               "guide_natural_level": 100, "guide_original_ratio": 80, "guide_left": "", "guide_right": ""},
    "sheet": {"max_sets": 12, "reasoning_effort": "medium", "skip_incomplete": True},
}

# 세트 규칙 (통일): 한 줄의 팁을 왼쪽부터 1~5 번이라 하면
#   오른손: 1번 = 엄지, 2번 = 검지, 3번 = 중지, 4번 = 약지, 5번 = 새끼
#   왼손  : 똑같이 1번 = 엄지 ... 5번 = 새끼 (뒤집지 않아요. 왼손은 화면에서 5 새끼 · 4 약지 · 3 중지 · 2 검지 · 1 엄지 로 놓여요)
FINGERS = ("thumb", "index finger", "middle finger", "ring finger", "little finger")
FINGER_KEYS = ("thumb", "index", "middle", "ring", "little")      # FINGERS 와 같은 순서 (1~5번)
FINGER_LABELS_EN = ("1 THUMB", "2 INDEX", "3 MIDDLE", "4 RING", "5 LITTLE")
FINGER_LABELS_KO = ("1 엄지", "2 검지", "3 중지", "4 약지", "5 새끼")
TIP_DIR_KO = {"up": "위", "down": "아래"}
TIP_BG_COLOR = (242, 242, 242)   # (예전 RGBA 팁용) 투명 바깥을 칠하는 단색

NAIL_LENGTHS = ("keep", "short", "medium", "long", "extra_long")
NAIL_SHAPES = ("almond", "oval", "round", "square", "squoval", "coffin", "stiletto")


class UserError(Exception):
    """사용자에게 그대로 보여 줄 오류 (status, 메시지, 오류코드 - api_schema.ErrorCode)."""

    DEFAULT_CODES = {400: "UPSTREAM_BAD_REQUEST", 404: "NOT_FOUND", 413: "FILE_TOO_LARGE", 422: "INVALID_REQUEST",
                     429: "RATE_LIMITED", 500: "INTERNAL_ERROR", 504: "UPSTREAM_TIMEOUT"}

    def __init__(self, status, msg, code=None):
        super().__init__(msg)
        self.status, self.msg = status, msg
        self.code = code or self.DEFAULT_CODES.get(status, "INTERNAL_ERROR")


def _read_yaml(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            data = yaml.safe_load(f) or {}
    except Exception as e:
        sys.exit(f"settings.yaml 형식이 잘못됐어요 (들여쓰기/콜론 확인):\n  {e}")
    if not isinstance(data, dict):
        sys.exit("settings.yaml 형식이 잘못됐어요 (맨 위가 'openai:' 같은 항목이어야 해요)")
    return data


def _merge(s, data):
    """settings.yaml 값을 기본값 위에 덮어요 (모르는 항목은 알려 주고 무시)."""
    for sec, vals in data.items():
        if sec not in s:
            print(f"! settings.yaml: 모르는 항목 '{sec}' 는 무시해요")
            continue
        if not isinstance(vals, dict):
            sys.exit(f"settings.yaml: '{sec}:' 아래 항목은 빈칸 2개로 들여써 주세요")
        for k, v in vals.items():
            if k not in s[sec]:
                print(f"! settings.yaml: 모르는 항목 '{sec}.{k}' 는 무시해요")
                continue
            s[sec][k] = "" if v is None else v


def _choice(sec, s, key, allowed):
    """값을 소문자로 다듬고, 고를 수 있는 값이 아니면 이유를 알려 주고 멈춰요."""
    v = str(s[sec][key]).strip().lower()
    if v not in allowed:
        shown = " / ".join(a if a else '""' for a in allowed)
        sys.exit(f"settings.yaml: {sec}.{key} 는 {shown} 중 하나예요 (지금: {v})")
    s[sec][key] = v


def _check(s):
    s["openai"]["model"] = str(s["openai"]["model"]).strip()
    _choice("openai", s, "complexity", ("",) + COMPLEXITY)
    _choice("openai", s, "input_fidelity", ("auto", "high", "low", "off"))
    for k in s["quality"]:
        _choice("quality", s, k, QUALITIES)
    s["design_analysis"]["model"] = str(s["design_analysis"]["model"]).strip()
    _choice("design_analysis", s, "reasoning_effort", ("",) + REASONING)
    _choice("sheet", s, "reasoning_effort", ("",) + REASONING)
    s["banner"]["max_designs"] = max(1, min(5, int(s["banner"]["max_designs"] or 5)))
    s["sheet"]["max_sets"] = max(1, min(30, int(s["sheet"]["max_sets"] or 12)))


def load_settings(path=SETTINGS_FILE):
    """settings.yaml 을 읽어 기본값 위에 덮어요 -> (설정, 파일을 읽었는지). 틀리면 이유를 알려 줘요."""
    s = copy.deepcopy(DEFAULTS)
    if not os.path.isfile(path):
        print("settings.yaml 이 없어서 기본 설정을 써요.")
        return s, False
    _merge(s, _read_yaml(path))
    _check(s)
    return s, True


def load_dotenv(path=os.path.join(REPO_ROOT, ".env")):
    """python-dotenv 없이 .env 의 KEY=VALUE 를 읽어요 (이미 있는 환경변수는 그대로 둬요)."""
    if not os.path.isfile(path):
        return
    with open(path, encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip().strip('"').strip("'")
            if k and v and not os.environ.get(k):
                os.environ[k] = v


def nail_length_shape(analysis, length="auto", shape="auto"):
    """요청(auto/직접) + 인식 결과 -> (손톱 길이, 손톱 모양)."""
    an = analysis or {}
    L = length if length in NAIL_LENGTHS else "auto"
    S_ = shape if shape in NAIL_SHAPES else "auto"
    if S_ == "auto":
        S_ = an.get("nail_shape") if an.get("nail_shape") in NAIL_SHAPES else "unknown"
    if L == "auto":
        L = an.get("nail_length") if an.get("nail_length") in NAIL_LENGTHS else "keep"
        if L == "keep" and S_ in ("stiletto", "coffin"):     # 길이를 못 봤어도 뾰족/코핀이면 길게
            L = "long"
    return L, S_


def save_debug(hand_name, images, text=None):
    """outputs/nailshot/<시각>_<사진>/ 에 보낸 사진 · 결과 · 프롬프트를 저장 (문제 확인용)."""
    try:
        d = os.path.join(OUTPUTS_DIR, datetime.now().strftime("%Y%m%d_%H%M%S_") + os.path.splitext(hand_name)[0])
        os.makedirs(d, exist_ok=True)
        for k, im in images.items():
            im.save(os.path.join(d, k + ".png"))
        if text:
            with open(os.path.join(d, "prompt_and_analysis.json"), "w", encoding="utf-8") as f:
                f.write(text)
    except Exception as e:
        print("  디버그 이미지 저장 실패:", e)
