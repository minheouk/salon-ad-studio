"""OpenAI 로 실제 생성하는 모델: 인식(luna.py) + 장면 생성(scene_gen.py) + 시작할 때 읽는 장면 · 손 정보."""
import base64
import io
import os
import sys
import threading

from openai import OpenAI

from nailshot.config import COMPLEXITY, DEFAULTS, NAILHAND_INFO, QUALITY, load_dotenv
from nailshot.cost import CostTracker, fmt_cost
from nailshot.luna import LunaMixin
from nailshot.scene_gen import SceneMixin
from nailshot.scenes import list_scenes, load_guide_hands, load_ref_hands, scene_contact_sheet


def _pick(cli, settings_val, env_key, default, settings_loaded, cli_name):
    """적용 순서: 실행 옵션 > settings.yaml > .env > 기본값 -> (값, 어디서 왔는지)"""
    if cli:
        return cli, f"실행 옵션 {cli_name}"
    if settings_loaded and settings_val:
        return settings_val, "settings.yaml"
    if os.environ.get(env_key):
        return os.environ[env_key].strip(), ".env"
    return default, "기본값" if default else "모델 기본값"


class OpenAIModel(LunaMixin, SceneMixin):
    def __init__(self, a):
        load_dotenv()
        if not os.environ.get("OPENAI_API_KEY"):
            sys.exit("OPENAI_API_KEY 가 없어요. .env 파일에 OPENAI_API_KEY=sk-... 를 넣거나 환경변수로 설정하세요.")
        self.a = a
        self._pick_model(a)
        self.dropped = set()          # 이 모델이 받지 않는다고 확인된 옵션
        self.bad_efforts = set()      # (인식 모델, effort) 중 거절된 조합
        self.client = OpenAI(timeout=a.timeout, max_retries=2)
        self.slots = threading.Semaphore(max(1, a.concurrency))   # 동시에 보내는 요청 수 (요금/속도 제한 보호)
        self.analysis_cache = {}
        self.analysis_pending = {}
        self.analysis_lock = threading.Lock()
        self.no_flex_size = False
        self.cost = CostTracker()
        self._print_models()
        self._load_scenes()
        self._load_hands()
        s = self.cost.summary()
        print(f"지금까지 사용: 오늘 {s['today']['count']}장 {fmt_cost(s['today']['usd'], s['today']['krw'])}"
              f" · 전체 {s['total']['count']}장 {fmt_cost(s['total']['usd'], s['total']['krw'])}")

    def _pick_model(self, a):
        o = a.settings["openai"]
        self.model, self.src_m = _pick(a.model, o["model"], "OPENAI_IMAGE_MODEL", DEFAULTS["openai"]["model"],
                                       a.settings_loaded, "--model")
        eff, self.src_e = _pick(a.effort, o["complexity"], "OPENAI_IMAGE_COMPLEXITY", "", a.settings_loaded, "--effort")
        eff = eff.lower()
        if eff and eff not in COMPLEXITY:
            sys.exit(f"구상 강도(complexity)는 low / medium / high 중 하나예요 (지금: {eff}, {self.src_e})")
        self.complexity = eff or None
        self.fidelity = o["input_fidelity"]
        for env_k, val, src in (("OPENAI_IMAGE_MODEL", self.model, self.src_m),
                                ("OPENAI_IMAGE_COMPLEXITY", eff, self.src_e)):
            ev = (os.environ.get(env_k) or "").strip()
            if ev and src != ".env" and ev.lower() != (val or "").lower():
                print(f"  (알림) .env 의 {env_k}={ev} 는 {src} 값이 우선이라 쓰이지 않아요")

    def _print_models(self):
        if not self.cost.price_for(self.model):
            print(f"! prices.json 에 '{self.model}' 가격이 없어서 비용 대신 토큰만 보여 줘요.")
        print(f"OpenAI 이미지 모델: {self.model} ({self.src_m})  |  "
              f"구상 강도(complexity): {self.complexity or '모델 기본값'} ({self.src_e})")
        print(f"품질: 빠르게={QUALITY[512]}, 기본={QUALITY[768]}, 고화질={QUALITY[1024]}  |  input_fidelity: {self.fidelity}")
        da = self.a.settings["design_analysis"]
        print(f"디자인 인식: {da['model']} (reasoning_effort: {da['reasoning_effort'] or '모델 기본값'})"
              + ("" if self.cost._lookup(self.cost.text_prices, da["model"]) else "  ! prices.json 에 가격 없음"))

    def _load_scenes(self):
        """장면 사진 목록 + 번호 붙인 모음 한 장 (인식 모델이 고르게)"""
        self.scene_hands, self.scene_url = list_scenes(), None
        try:
            sheet = scene_contact_sheet(self.scene_hands)
        except Exception as e:
            print("! nailhand 장면 사진 모음을 만들지 못했어요:", e)
            return
        if sheet:
            buf = io.BytesIO()
            sheet.save(buf, "JPEG", quality=85)
            self.scene_url = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
            print(f"장면 사진(nailhand): {len(self.scene_hands)}장 · 분위기 "
                  f"{len(set(x['category'] for x in self.scene_hands))}가지")

    def _load_hands(self):
        """레퍼런스 손 정보는 파일을 읽기만 해요 (인식 모델 호출 · 파일 쓰기 없음, 요금 없음).
        틀린 곳은 hand_info/nailhand/ · hand_info/reference/ 의 JSON 을 직접 고치고 서버를 다시 켜면 돼요"""
        self.sides, self.fingers = {}, {}
        try:
            self.sides, self.fingers = load_ref_hands(NAILHAND_INFO, self.scene_hands)
        except Exception as e:
            print(f"! nailhand 손 정보 파일을 읽지 못했어요 (손가락은 이미지 모델이 알아서 찾아요): {type(e).__name__}: {e}")
        self.guides = {}
        b = self.a.settings["banner"]
        try:
            self.guides = load_guide_hands({"left": b.get("guide_left"), "right": b.get("guide_right")})
        except Exception as e:
            print(f"! 참조용 손(reference)을 읽지 못했어요 (예시 없이 그려요): {type(e).__name__}: {e}")
        if self.guides:
            print("참조용 손 (reference): " + ", ".join(
                f"{'왼손' if s == 'left' else '오른손'} {os.path.basename(g['path'])} 손톱 {len(g['geo'])}개"
                for s, g in self.guides.items()))

    def hand_side(self, hand_id):
        """장면 사진이 왼손인지 오른손인지 양손인지 ('left' | 'right' | 'both'). 모르면 오른손.
        레퍼런스 손가락 정보(hand_fingers.json)가 있으면 그걸 먼저 써요."""
        hands = self.ref_hands(hand_id)
        if hands:
            sides = {h["side"] for h in hands}
            return "both" if len(sides) > 1 else sides.pop()
        return self.sides.get(hand_id) or self.sides.get(os.path.basename(str(hand_id))) or "right"

    def ref_hands(self, hand_id):
        """레퍼런스 사진의 손들 [{"side", "nails": {1~5: (x, y)}, "geo"}] (보이는 손톱만). 없으면 None."""
        return self.fingers.get(hand_id) or self.fingers.get(os.path.basename(str(hand_id))) or None
