"""경로 · 기본 설정 · settings.yaml 읽기 · 공통 상수 (사진은 data/ 또는 /opt/shared/data 에서 읽어요)."""
import os
import sys
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))     # src/pipelines/model (nail_server.py 가 있는 곳)

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(ROOT)))   # 레포 맨 위 (.env · data/ · outputs/ · logs/)

# 사진은 레포에 커밋하지 않아요: 팀 VM 은 /opt/shared/data, 내 PC 는 레포의 data/ 에서 읽어요
DATA_DIR = "/opt/shared/data" if os.path.isdir("/opt/shared/data") else os.path.join(REPO_ROOT, "data")

NAILHAND = os.path.join(DATA_DIR, "nailshot", "nailhand")     # 장면 사진: nailhand/<분위기(키워드)>/<사진>

GUIDE_DIR = os.path.join(DATA_DIR, "nailshot", "reference")   # 참조용 손 사진 (거울 잡은 손)

NAIL_REF_DIR = os.path.join(DATA_DIR, "nailshot", "nail_ref")  # 팁 모양 표본 사진

# 손 정보 JSON (사진이 아니라 설정) 은 레포에 있어요
NAILHAND_INFO = os.path.join(ROOT, "hand_info", "nailhand")

GUIDE_INFO = os.path.join(ROOT, "hand_info", "reference")

WEB = os.path.join(ROOT, "web")

NO_CACHE = {"Cache-Control": "no-cache, no-store, must-revalidate"}   # 브라우저가 예전 화면을 쓰지 않게

PRICES_FILE = os.path.join(ROOT, "prices.json")

SETTINGS_FILE = os.path.join(ROOT, "settings.yaml")

USAGE_LOG = os.path.join(REPO_ROOT, "logs", "nailshot_usage_log.csv")

OUTPUTS_DIR = os.path.join(REPO_ROOT, "outputs", "nailshot")

REPORT_DIR = os.path.join(OUTPUTS_DIR, "reports")            # 실험 보고서 (엑셀)

MAX_UPLOAD = 10 * 1024 * 1024

EXTS = (".jpg", ".jpeg", ".png", ".webp")

QUALITY = {512: "low", 640: "medium", 768: "medium", 1024: "high"}   # settings.yaml 의 quality 로 바뀌어요

COMPLEXITY = ("low", "medium", "high")

QUALITIES = ("low", "medium", "high", "xhigh", "max", "auto")

REASONING = ("none", "minimal", "low", "medium", "high", "xhigh", "max")

DEFAULTS = {
    "openai": {"model": "gpt-image-1.5", "complexity": "", "input_fidelity": "auto"},
    "quality": {"fast": "low", "normal": "medium", "high": "high"},
    "request": {"design_max_size": 1024, "concurrency": 2, "timeout_sec": 240,
                "partial_images": 2, "canvas_long_side": 1024, "api_output_format": "webp", "look_block": True},
    "server": {"port": 8002, "hide_cost": False, "result_format": "jpeg", "api_docs": True},
    "debug": {"save_images": True},
    "design_analysis": {"enabled": True, "model": "gpt-5.4-mini", "reasoning_effort": "low",
                        "crop_reference": True, "reject_if_no_nails": True,
                        "tip_check_size": 768, "tip_chart_height": 480},
    "nail_extend": {"enabled": True, "medium": 0.4, "long": 0.95, "extra_long": 1.5},
    "banner": {"max_designs": 5, "tip_paste": False, "tip_paste_after": True, "tip_guide": False, "guide_inset": True,
               "guide_model": True, "guide_lock_direction": True, "scene_ref_guide": True,
               "guide_quality": "medium", "original_ratio": 70, "natural_level": 50, "guide_natural_level": 100,
               "guide_finger_crops": True, "scene_tip_images": True, "scene_design_from_guide": True, "scene_ornament_original": True, "guide_ornament_original": True, "scene_hide_hidden": True, "scene_crop_max_pad": 0.1, "scene_tip_length": True,
               "scene_guide_image": True, "scene_guide_scale": 0.5,
               "auto_check": True, "check_candidates": 1, "check_early_stop": True, "check_retries": 0,
               "check_fix_crop": True, "check_delta_e": 0,
               "guide_original_ratio": 80, "guide_ornament_original_ratio": 70,
               "tip_change_drink": True, "guide_left": "", "guide_right": ""},
    "sheet": {"enabled": True, "max_sets": 12, "reasoning_effort": "medium", "skip_incomplete": True,
              "set_end_margin": 0.8, "set_outside_fade": 1.0, "gap_check": True, "gap_split": 1.6, "gap_clear": 1.3},
}


def _read_yaml(path):
    import yaml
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


def _choice(sec, key, value, allowed, empty_ok=False):
    """소문자로 다듬은 값이 allowed 중 하나인지 확인해요."""
    v = str(value).strip().lower()
    if v not in allowed and not (empty_ok and v == ""):
        sys.exit(f"settings.yaml: {sec}.{key} 는 {' / '.join(allowed)}" + (' / ""' if empty_ok else "")
                 + f" 중 하나예요 (지금: {v})")
    return v


def _check_openai(s):
    o, q = s["openai"], s["quality"]
    o["model"] = str(o["model"]).strip()
    o["complexity"] = _choice("openai", "complexity", o["complexity"], COMPLEXITY, empty_ok=True)
    o["input_fidelity"] = _choice("openai", "input_fidelity", o["input_fidelity"], ("auto", "high", "low", "off"))
    for k in q:
        q[k] = _choice("quality", k, q[k], QUALITIES)


def _int_in(v, default, lo, hi):
    """정수 설정값 -> lo~hi 안으로 (읽을 수 없으면 default)"""
    try:
        return max(lo, min(hi, int(v)))
    except (TypeError, ValueError):
        return default


def _check_rest(s):
    d = s["design_analysis"]
    d["model"] = str(d["model"]).strip()
    d["reasoning_effort"] = _choice("design_analysis", "reasoning_effort", d["reasoning_effort"], REASONING, True)
    d["tip_check_size"] = _int_in(d.get("tip_check_size"), 768, 256, 1024)
    d["tip_chart_height"] = _int_in(d.get("tip_chart_height"), 480, 200, 768)
    b = s["banner"]
    b["max_designs"] = max(1, min(5, int(b["max_designs"] or 5)))
    sh = s["sheet"]
    sh["max_sets"] = max(1, min(30, int(sh["max_sets"] or 12)))
    sh["reasoning_effort"] = _choice("sheet", "reasoning_effort", sh["reasoning_effort"], REASONING, True)
    ne = s["nail_extend"]
    for k in ("medium", "long", "extra_long"):
        try:
            ne[k] = max(0.0, min(3.0, float(ne[k])))
        except (TypeError, ValueError):
            sys.exit(f"settings.yaml: nail_extend.{k} 는 0~3 사이 숫자예요 (지금: {ne[k]})")


def load_settings(path=SETTINGS_FILE):
    """settings.yaml 을 읽어 기본값 위에 덮어요. 파일이 없거나 틀리면 이유를 알려 줘요."""
    import copy
    s = copy.deepcopy(DEFAULTS)
    if not os.path.isfile(path):
        print("settings.yaml 이 없어서 기본 설정을 써요.")
        return s, False
    _merge(s, _read_yaml(path))
    _check_openai(s)
    _check_rest(s)
    return s, True


# 세트 규칙 (통일): 한 줄의 팁을 왼쪽부터 1~5 번이라 하면
#   오른손: 1번 = 엄지, 2번 = 검지, 3번 = 중지, 4번 = 약지, 5번 = 새끼
#   왼손  : 똑같이 1번 = 엄지 ... 5번 = 새끼 (뒤집지 않아요. 왼손은 화면에서 5 새끼 · 4 약지 · 3 중지 · 2 검지 · 1 엄지 로 놓여요)
FINGERS = ("thumb", "index finger", "middle finger", "ring finger", "little finger")

FINGER_KEYS = ("thumb", "index", "middle", "ring", "little")      # FINGERS 와 같은 순서 (1~5번)

TIP_DIR_KO = {"up": "위", "down": "아래"}

FINGER_LABELS_EN = ("1 THUMB", "2 INDEX", "3 MIDDLE", "4 RING", "5 LITTLE")

FINGER_LABELS_KO = ("1 엄지", "2 검지", "3 중지", "4 약지", "5 새끼")

TIP_BG_COLOR = (242, 242, 242)   # (예전 RGBA 팁용) 투명 바깥을 칠하는 단색


class _RetryFixedSize(Exception):
    """모델이 원하는 크기(WxH)를 거절했을 때 정해진 크기로 다시 보내기 위한 신호."""


class UserError(Exception):
    """사용자에게 그대로 보여 줄 오류 (status, 메시지, 오류코드 - api_schema.ErrorCode)."""

    DEFAULT_CODES = {400: "UPSTREAM_BAD_REQUEST", 404: "NOT_FOUND", 413: "FILE_TOO_LARGE", 422: "INVALID_REQUEST",
                     429: "RATE_LIMITED", 500: "INTERNAL_ERROR", 504: "UPSTREAM_TIMEOUT"}

    def __init__(self, status, msg, code=None):
        super().__init__(msg)
        self.status, self.msg = status, msg
        self.code = code or self.DEFAULT_CODES.get(status, "INTERNAL_ERROR")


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


OUTPUT_RATIO = (4, 5)      # 배너/장면 결과 사진 비율 (가로:세로)

# ---------------------------------------------------------------------------------------------- 긴 손톱
# 손 사진 마스크는 원래 짧은 손톱 크기라서, 길고 뾰족한 디자인은 손끝에서 잘려요.
# -> 손톱마다 손가락 방향으로 마스크를 늘이고(길이), 끝으로 갈수록 좁혀요(모양).
NAIL_LENGTHS = ("keep", "short", "medium", "long", "extra_long")

NAIL_SHAPES = ("almond", "oval", "round", "square", "squoval", "coffin", "stiletto")

NAIL_TAPER = {"stiletto": 0.92, "almond": 0.7, "oval": 0.5, "round": 0.4, "coffin": 0.38, "squoval": 0.18,
              "square": 0.08, "unknown": 0.5}


def nail_plan(analysis, length="auto", shape="auto", settings=None):
    """요청(auto/직접) + 인식 결과 -> (길이, 모양, 늘이는 비율, 좁히는 정도)."""
    ext = (settings or DEFAULTS)["nail_extend"]
    an = analysis or {}
    L = length if length in NAIL_LENGTHS else "auto"
    S_ = shape if shape in NAIL_SHAPES else "auto"
    if S_ == "auto":
        S_ = an.get("nail_shape") if an.get("nail_shape") in NAIL_SHAPES else "unknown"
    if L == "auto":
        if not ext["enabled"]:
            L = "keep"
        else:
            L = an.get("nail_length") if an.get("nail_length") in NAIL_LENGTHS else "keep"
            if L == "keep" and S_ in ("stiletto", "coffin"):     # 길이를 못 봤어도 뾰족/코핀이면 길게
                L = "long"
    ratio = {"keep": 0.0, "short": 0.0}.get(L, float(ext.get(L, 0) or 0))
    return L, S_, ratio, NAIL_TAPER.get(S_, 0.5)


def save_debug(hand_name, images, text=None):
    """outputs/nailshot/<시각>_<손>/ 에 디자인 참고·보낸 사진·마스크·API 원본·보정본·결과·프롬프트를 저장 (문제 확인용)."""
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
