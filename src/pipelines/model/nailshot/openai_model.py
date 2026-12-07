"""OpenAI 모델 묶음 (설정 · 장면 · 손 정보 읽기 + 믹스인)."""
import os
import sys
import threading

from nailshot.auto_check import CheckMixin
from nailshot.config import COMPLEXITY, DEFAULTS, NAILHAND_INFO, QUALITY, load_dotenv
from nailshot.cost import CostTracker, fmt_cost
from nailshot.guide_gen import GuideMixin
from nailshot.images import b64_jpeg
from nailshot.luna import LunaMixin
from nailshot.scene_gen import SceneMixin
from nailshot.scenes import list_scenes, load_guide_hands, load_ref_hands, scene_contact_sheet


def _pick(cli, cli_src, setting, env_key, default, default_src):
    """적용 순서: 실행 옵션 > settings.yaml > .env > 기본값 -> (값, 어디서)"""
    if cli:
        return cli, cli_src
    if setting:
        return setting, "settings.yaml"
    if os.environ.get(env_key):
        return os.environ[env_key], ".env"
    return default, default_src


def _drop_content(*, data, **kwargs):
    """Langfuse 기록에서 프롬프트 · 사진 · 답변 내용을 지워요. 모델 · 토큰 · 시간 · 비용 숫자는 남아요."""
    return "[기록 안 함]"


def _openai_client(timeout):
    """-> (OpenAI 클라이언트, Langfuse 또는 None)
    langfuse 가 설치된 환경(모델팀 도커)에서만 호출을 Langfuse 에 기록해요. 서비스 · 서빙에는 설치하지 않아요."""
    try:
        from langfuse import Langfuse
        from langfuse.openai import OpenAI
    except ImportError:
        from openai import OpenAI
        return OpenAI(timeout=timeout, max_retries=2), None
    return OpenAI(timeout=timeout, max_retries=2), Langfuse(mask=_drop_content)


def _image_usage(usage):
    """images.edit 의 usage -> Langfuse 토큰 기록 (total 을 넣으면 Langfuse 가 두 번 더해 보여서 빼요)"""
    if usage is None:
        return None
    return {"input": usage.input_tokens, "output": usage.output_tokens}


class OpenAIModel(LunaMixin, CheckMixin, GuideMixin, SceneMixin):

    def __init__(self, a):
        load_dotenv()
        if not os.environ.get("OPENAI_API_KEY"):
            sys.exit("OPENAI_API_KEY 가 없어요. 레포 맨 위 .env 파일에 OPENAI_API_KEY=sk-... 를 넣거나 환경변수로 설정하세요.")
        self.a = a
        src_m, src_e = self._pick_model(a)
        self.dropped = set()          # 이 모델이 받지 않는다고 확인된 옵션
        self.bad_efforts = set()      # (인식 모델, effort) 중 거절된 조합
        self.client, self.langfuse = _openai_client(a.timeout)
        self.slots = threading.Semaphore(max(1, a.concurrency))   # 동시에 보내는 요청 수 (요금/속도 제한 보호)
        self.analysis_cache = {}
        self.analysis_pending = {}
        self.analysis_lock = threading.Lock()
        self.no_flex_size = False
        self.cost = CostTracker()
        self._print_models(src_m, src_e)
        self._load_scenes()
        self._load_hands()
        s = self.cost.summary()
        print(f"한 번에 올릴 수 있는 사진: {a.settings['banner']['max_designs']}장")
        print(f"지금까지 사용: 오늘 {s['today']['count']}장 {fmt_cost(s['today']['usd'], s['today']['krw'])}"
              f" · 전체 {s['total']['count']}장 {fmt_cost(s['total']['usd'], s['total']['krw'])}")

    def _edit_once(self, kw, st, on_partial_b64):
        """images.edit 는 langfuse.openai 가 자동 기록하지 않아서 직접 기록해요 (모델 · 토큰 · 시간 · 오류)."""
        if self.langfuse is None:
            return super()._edit_once(kw, st, on_partial_b64)
        with self.langfuse.start_as_current_observation(
                name="OpenAI-image-edit", as_type="generation", model=kw["model"]) as gen:
            b64, usage = super()._edit_once(kw, st, on_partial_b64)
            gen.update(usage_details=_image_usage(usage))
        return b64, usage

    def _pick_model(self, a):
        """이미지 모델 · 구상 강도(complexity) 정하기 -> (모델을 정한 곳, 강도를 정한 곳)"""
        o, loaded = a.settings["openai"], a.settings_loaded
        self.model, src_m = _pick(a.model, "실행 옵션 --model", o["model"] if loaded else "", "OPENAI_IMAGE_MODEL",
                                  DEFAULTS["openai"]["model"], "기본값")
        eff, src_e = _pick(a.effort, "실행 옵션 --effort", o["complexity"] if loaded else "",
                           "OPENAI_IMAGE_COMPLEXITY", "", "모델 기본값")
        if src_e == ".env":
            eff = eff.strip().lower()
        if eff and eff not in COMPLEXITY:
            sys.exit(f"구상 강도(complexity)는 low / medium / high 중 하나예요 (지금: {eff}, {src_e})")
        self.complexity = eff or None
        self.fidelity = o["input_fidelity"]
        for env_k, val, src in (("OPENAI_IMAGE_MODEL", self.model, src_m), ("OPENAI_IMAGE_COMPLEXITY", eff, src_e)):
            ev = (os.environ.get(env_k) or "").strip()
            if ev and src != ".env" and ev.lower() != (val or "").lower():
                print(f"  (알림) .env 의 {env_k}={ev} 는 {src} 값이 우선이라 쓰이지 않아요")
        return src_m, src_e

    def _print_models(self, src_m, src_e):
        if self.model == "gpt-image-1":
            print("! gpt-image-1 은 2026-10-23 에 종료됐어요. gpt-image-1.5 / gpt-image-2 등으로 바꾸세요.")
        if not self.cost.price_for(self.model):
            print(f"! prices.json 에 '{self.model}' 가격이 없어서 비용 대신 토큰만 보여 줘요.")
        print(f"OpenAI 이미지 모델: {self.model} ({src_m})  |  구상 강도(complexity): {self.complexity or '모델 기본값'} ({src_e})")
        print(f"품질: 빠르게={QUALITY[512]}, 기본={QUALITY[768]}, 고화질={QUALITY[1024]}  |  input_fidelity: {self.fidelity}")
        da = self.a.settings["design_analysis"]
        if da["enabled"]:
            print(f"디자인 인식: {da['model']} (reasoning_effort: {da['reasoning_effort'] or '모델 기본값'})"
                  + ("" if self.cost._lookup(self.cost.text_prices, da["model"]) else "  ! prices.json 에 가격 없음"))
        else:
            print("디자인 인식: 끔 (사진을 그대로 참고 이미지로 써요)")

    def _load_scenes(self):
        """장면 사진(nailhand) 목록과, 인식 모델에 보여 줄 번호 붙인 모음 1장"""
        self.scene_hands, self.scene_url = [], None
        if not self.a.settings["design_analysis"]["enabled"]:
            return
        try:
            self.scene_hands = list_scenes()
            sheet = scene_contact_sheet(self.scene_hands)
            if sheet:
                self.scene_url = "data:image/jpeg;base64," + b64_jpeg(sheet, 85)
                print(f"장면 사진(nailhand): {len(self.scene_hands)}장 · 분위기 "
                      f"{len(set(x['category'] for x in self.scene_hands))}가지")
        except Exception as e:
            print("! nailhand 장면 사진 모음을 만들지 못했어요:", e)
            self.scene_hands, self.scene_url = [], None

    def _load_hands(self):
        """레퍼런스 손 정보는 파일을 읽기만 해요 (인식 모델 호출 · 파일 쓰기 없음, 요금 없음)
        hand_info/nailhand/hand_fingers.json(손톱 위치) + hand_side.json(왼손/오른손) + thumb_visible.json(엄지 보임)
        틀린 곳은 이 파일들을 직접 고치고 서버를 다시 켜면 돼요"""
        self.sides, self.fingers = {}, {}
        try:
            self.sides, self.fingers = load_ref_hands(NAILHAND_INFO, self.scene_hands or list_scenes())
        except Exception as e:
            print(f"! nailhand 손 정보 파일을 읽지 못했어요 (손가락은 이미지 모델이 알아서 찾아요): {type(e).__name__}: {e}")
        self.guides = {}
        try:
            b0 = self.a.settings["banner"]
            self.guides = load_guide_hands({"left": b0.get("guide_left"), "right": b0.get("guide_right")})
            if self.guides:
                print("참조용 손 (reference): " + ", ".join(
                    f"{'왼손' if s == 'left' else '오른손'} {os.path.basename(g['path'])} 손톱 {len(g['geo'])}개"
                    for s, g in self.guides.items()))
        except Exception as e:
            print(f"! 참조용 손(reference)을 읽지 못했어요 (예시 없이 그려요): {type(e).__name__}: {e}")

    def hand_side(self, hand_id):
        """손 사진이 왼손인지 오른손인지 양손인지 ('left' | 'right' | 'both'). 모르면 오른손.
        레퍼런스 손가락 인식(hand_fingers.json)이 있으면 그걸 먼저 써요."""
        hands = self.ref_hands(hand_id)
        if hands:
            sides = {h["side"] for h in hands}
            return "both" if len(sides) > 1 else sides.pop()
        return self.sides.get(hand_id) or self.sides.get(os.path.basename(str(hand_id))) or "right"

    def ref_hands(self, hand_id):
        """레퍼런스 사진의 손들 [{"side", "nails": {1~5: (x, y)}}] (보이는 손톱만).
        hand_info/nailhand/hand_fingers.json + hand_side.json + thumb_visible.json 을 읽은 그대로 (load_ref_hands). 없으면 None."""
        f = getattr(self, "fingers", {}) or {}
        return f.get(hand_id) or f.get(os.path.basename(str(hand_id))) or None
