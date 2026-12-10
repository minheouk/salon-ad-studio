"""장면 사진 생성 (SceneMixin)."""
import base64
import io
import json
import os
import re
import time

from nailshot.auto_check import auto_check_cfg
from nailshot.config import (
    FINGER_KEYS,
    FINGERS,
    OUTPUT_RATIO,
    QUALITY,
    TIP_BG_COLOR,
    UserError,
    _RetryFixedSize,
    nail_plan,
    save_debug,
)
from nailshot.cost import fmt_cost
from nailshot.fingers import finger_map, finger_text, tips_by_finger, worn_text
from nailshot.geometry import geo_move, geo_points, orient_text, side_view_text
from nailshot.images import canvas_size, crop_to_ratio, frame_ratio, pad_to_ratio, png_bytes
from nailshot.paste import _nail_box, paste_tips, tip_flat
from nailshot.prompt_text import (
    add_look,
    character_dir_text,
    zone_text,
    is_pointed,
    natural_level,
    orig_ratio,
    original_set_image,
    ornament_3d_text,
    ornament_source_text,
    ornament_text,
    raised_fingers,
    scene_fingers_text,
    scene_natural_prompt,
    scene_object,
    scene_ref_text,
    thumb_too_small,
    tip_ornaments,
    tip_shape_text,
)
from nailshot.prompts_image import (
    NAIL_TIP_EN,
    OWN_SHAPE_TIP_EN,
    OWN_SHAPE_WORN_EN,
    POINTED_EN,
    SCENE_DRINK_KEEP,
    SCENE_FROM_GUIDE_PROMPT,
    SCENE_PROMPT,
)
from nailshot.report import run_note
from nailshot.scene_fit import SCENE_CROP_MAX_PAD, fit_scene
from nailshot.scene_guide import (
    GUIDE_FINGER_CROPS,
    NAIL_GUIDE_EN,
    GUIDE_ONLY_EN,
    GUIDE_SHAPE_EN,
    PRETURN_ORIG_EN,
    SCENE_DESIGN_FROM_GUIDE,
    SCENE_GUIDE_IMAGE,
    SCENE_GUIDE_SCALE,
    SCENE_PRETURN,
    SCENE_TIP_IMAGES,
    SCENE_TIP_LENGTH,
    finger_map_text,
    closeup_fingers_text,
    closeups_ref_text,
    hidden_refs_text,
    hide_fingers,
    guide_finger_crops,
    mark_closeup,
    nail_guide_image,
    scene_dirs,
    scene_tip_detail_text,
    tip_end_points,
    tip_length_text,
    turn_deg,
    turn_image,
)
from nailshot.tip_chart import tip_chart


class SceneMixin:
    """장면 사진(nailhand) 생성: 손톱을 새 디자인으로 + 음료 색 · 배경"""

    def flex_size(self):
        """원하는 크기(WxH)로 그릴 수 있는 모델인지 (gpt-image-2, 2.5 계열)."""
        m = self.model
        return not self.no_flex_size and (m == "gpt-image-2" or m.startswith("gpt-image-2-") or m.startswith("gpt-image-2.5"))

    def _edit_once(self, kw, st, on_partial_b64):
        """images.edit 한 번 -> (b64, usage). 스트림이면 중간 그림을 on_partial_b64 로 넘겨요."""
        r = self.client.images.edit(**kw)
        if not st["stream"]:
            return r.data[0].b64_json, getattr(r, "usage", None)
        final = None
        for ev in r:
            t = getattr(ev, "type", "")
            if t.endswith("partial_image"):
                if on_partial_b64:
                    on_partial_b64(ev.b64_json, ev.partial_image_index)
            elif t.endswith("completed"):
                final = ev
        if final is None:
            raise RuntimeError("OpenAI 스트림이 완성 이미지 없이 끝났어요")
        return final.b64_json, getattr(final, "usage", None)

    def _drop_unsupported(self, kw, st, e):
        """이 모델이 받지 않는 옵션은 빼요 (다음부터는 안 보냄). 뺄 게 없으면 원래 오류를 그대로 올려요."""
        msg = (getattr(e, "message", "") or str(e)).lower()
        if self.flex_size() and "size" in msg:
            raise _RetryFixedSize() from e
        bad = [k for k in ("complexity", "input_fidelity", "output_compression", "output_format",
                           "partial_images") if k in kw and k in msg]
        if "partial_images" in bad or ("stream" in msg and st["stream"]):
            kw.pop("stream", None)
            kw.pop("partial_images", None)
            st["stream"] = False
            self.dropped.update({"stream", "partial_images"})
            bad = [b for b in bad if b != "partial_images"]
        elif not bad:
            raise e
        for k in bad:
            kw.pop(k, None)
            self.dropped.add(k)
        print(f"  ! {self.model} 가 받지 않는 옵션을 빼고 다시 보내요: {msg[:120]}")

    @staticmethod
    def _upstream_error(e):
        """OpenAI 오류 -> 사용자에게 보여 줄 UserError (모르는 오류면 None)"""
        import openai
        if isinstance(e, openai.AuthenticationError):
            return UserError(500, "OpenAI API 키가 올바르지 않아요 (.env 확인)", "UPSTREAM_AUTH")
        if isinstance(e, openai.RateLimitError):
            return UserError(429, "OpenAI 사용량/요금 한도에 걸렸어요. 잠시 후 다시 시도하거나 결제 한도를 확인하세요.", "RATE_LIMITED")
        if isinstance(e, openai.BadRequestError):
            msg = getattr(e, "message", str(e))
            if "safety" in msg.lower() or "moderation" in msg.lower():
                return UserError(400, "OpenAI 안전 필터에 걸린 사진이에요. 다른 디자인 사진으로 시도해 주세요.", "CONTENT_POLICY")
            return UserError(400, f"OpenAI 요청 오류: {msg[:200]}", "UPSTREAM_BAD_REQUEST")
        if isinstance(e, (openai.APITimeoutError, openai.APIConnectionError)):
            return UserError(504, "OpenAI 서버에 연결하지 못했어요. 인터넷 연결을 확인하고 다시 시도하세요.", "UPSTREAM_TIMEOUT")
        return None

    def _image_call(self, kw, on_partial_b64=None):
        """OpenAI images.edit 호출 (손톱 입히기·배너 공통) -> (b64, usage, ms).
        받지 않는 옵션은 빼고 한 번 더 보내고, 오류는 사용자에게 보여 줄 UserError 로 바꿔요."""
        import openai
        st = {"stream": bool(kw.get("stream"))}
        with self.slots:
            t0 = time.time()                      # 자리(slots)를 얻은 뒤부터: 줄 서서 기다린 시간은 생성 시간에 안 넣어요
            try:
                try:
                    b64, usage = self._edit_once(kw, st, on_partial_b64)
                except openai.BadRequestError as e:
                    self._drop_unsupported(kw, st, e)
                    t0 = time.time()
                    b64, usage = self._edit_once(kw, st, on_partial_b64)
            except _RetryFixedSize:
                raise
            except openai.OpenAIError as e:
                ue = self._upstream_error(e)
                if ue is None:
                    raise
                raise ue from e
        return b64, usage, int((time.time() - t0) * 1000)

    def _image_options(self, kw, stream):
        """모델별 공통 옵션 (input_fidelity / complexity / 출력 형식 / 중간 그림)."""
        R = self.a.settings["request"]
        if self.fidelity == "auto":
            if self.model.startswith("gpt-image-1.5"):
                kw["input_fidelity"] = "high"
        elif self.fidelity in ("high", "low") and not self.model.startswith("gpt-image-2"):
            kw["input_fidelity"] = self.fidelity
        if self.complexity:
            kw["complexity"] = self.complexity
        fmt = str(R["api_output_format"]).lower()
        if fmt in ("webp", "jpeg"):
            kw["output_format"], kw["output_compression"] = fmt, 95
        if stream:
            kw["stream"], kw["partial_images"] = True, max(1, min(3, int(R["partial_images"])))
        for k in self.dropped:
            kw.pop(k, None)
        return kw

    # ------------------------------------------------------------------------------------------
    # 2단계 (scene): nailhand 장면 사진의 손톱을 새 디자인으로 + 음료 색 · 배경 바꾸기 (마스크 없음)
    # ------------------------------------------------------------------------------------------
    def generate_scene(self, scene, design, desc="", size=None, scene_id="", analysis=None, on_partial=None,
                       nail_length="auto", nail_shape="auto", tip_images=None, set_image=None, set_hide=None):
        """set_hide(팁 번호들) -> 그 팁을 회색으로 덮은 원본 세트 사진 (장면에 없는 손가락용, 없으면 None)"""
        args = (scene, design, desc, size, scene_id, analysis, on_partial, nail_length, nail_shape, tip_images, set_image,
                set_hide)
        try:
            return self._generate_scene(*args)
        except _RetryFixedSize:
            self.no_flex_size = True
            return self._generate_scene(*args)

    # ------------------------------------------------------------------ 장면 공통
    def _canvas_wh(self):
        """결과는 항상 OUTPUT_RATIO -> 보내는 캔버스 크기 (장면 전체를 그리니 조금 크게 - 손톱이 작아지지 않게)"""
        rw, rh = OUTPUT_RATIO
        if self.flex_size():
            L = int(self.a.settings["request"]["canvas_long_side"]) * 5 // 4
            return max(256, round(L * rw / rh / 16) * 16), max(256, round(L / 16) * 16)
        return canvas_size(rw, rh)

    @staticmethod
    def _drink_bg(an, new=False):
        """luna 가 고른 음료 색 · 배경 (없으면 인식한 팁 디자인에 어울리게)"""
        design_hint = (an.get("design_en") or "").strip()[:400]     # luna 가 인식한 팁 디자인 (음료 · 배경 고르는 데만)
        drink = (an.get("scene_drink_en") or "").strip() or (
            f"a color that harmonizes with this nail design: {design_hint}" if design_hint
            else "a color that harmonizes with the new nail colors" if new else "a color that harmonizes with the nail colors")
        bg = (an.get("scene_background_en") or "").strip() or (
            f"a new softly blurred background whose colors and mood match this nail design: {design_hint}" if design_hint
            else "a new softly blurred background whose colors and mood match the new nail design" if new
            else "a new softly blurred background")
        return drink, bg

    def _scene_obj(self, scene_id):
        cat = next((s["category"] for s in self.scene_hands if s["id"] == scene_id), scene_id.split("/")[0])
        return scene_object(cat)

    def _draw(self, kw, on_partial):
        """그리기 호출 (중간 그림이 오면 on_partial 로) -> (b64, usage, ms)"""
        from PIL import Image
        stream = bool(on_partial) and int(self.a.settings["request"]["partial_images"]) > 0
        self._image_options(kw, stream)

        def preview(b64, idx):
            try:
                on_partial(Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB"), idx)
            except Exception as e:
                print("  미리보기 실패:", e)
        return self._image_call(kw, preview if stream else None)

    def _bill(self, analysis):
        """인식 비용은 그 사진을 처음 쓴 결과에만 붙여요"""
        if not analysis:
            return analysis
        first = self.analysis_cache.get(analysis.get("key"), {}).pop("unbilled", False)
        return dict(analysis, billed_usd=(analysis.get("usd") or 0.0) if first else 0.0)

    def _add_usd(self, info, usd):
        info["usd"] = float(info.get("usd") or 0.0) + usd
        info["krw"] = info["usd"] * self.cost.krw if self.cost.krw else None

    # ------------------------------------------------------------------ ① ~ ⑤ 흐름 (tip_paste_after)
    def _bg_drink_part(self, drink_word, drink):
        if self.a.settings["banner"].get("tip_change_drink", True):
            return (f"(2) DRINK: change the color of the {drink_word} to: {drink.rstrip('.')}. Keep the same glass/cup/"
                    "bottle shape, liquid level, garnish position, bubbles, foam, reflections and refraction - only "
                    "its color and look change. ")
        return f"(2) DRINK: keep the {drink_word} exactly as it is. "

    def _bg_geos(self, sp, hands, mv, w_scale):
        """손톱 방향(nailhand JSON) - 프롬프트 안내 · 가이드 그림 · 동그란 사진 넣을 자리 피하기에 써요"""
        for h in hands:
            geo_c = {k: geo_move(g, mv, w_scale) for k, g in (h.get("geo") or {}).items()}
            sp.keep += [p for k, g in geo_c.items() if k in sp.tip_fingers for p in geo_points(g)]
            sp.geo_all.append(geo_c)

    @staticmethod
    def _add_guide_image(sp):
        """손가락 위치 가이드 그림 (숫자 좌표 대신): 손톱 윤곽(luna 가 고친 뒤 자리) + T/I/M/R/L + 끝점 -> 이미지 번호"""
        from PIL import Image
        bn = sp.bn
        if not bn.get("scene_guide_image", SCENE_GUIDE_IMAGE):
            return None
        gs = min(1.0, max(0.25, float(bn.get("scene_guide_scale", SCENE_GUIDE_SCALE) or SCENE_GUIDE_SCALE)))
        gcan = sp.canvas if gs >= 1.0 else sp.canvas.resize((max(64, round(sp.cw * gs)), max(64, round(sp.ch * gs))),
                                                            Image.LANCZOS)
        nimg = nail_guide_image(gcan, sp.geo_all, sp.tip_fingers, sp.ends)      # 작은 그림에 바로 그려요 (선 · 라벨 또렷)
        if nimg is None:
            return None
        sp.images.append(("nail_guide.png", png_bytes(nimg), "image/png"))
        print(f"  (손가락 위치 가이드 그림 = 이미지{len(sp.images)} {nimg.width}x{nimg.height}: 손톱 윤곽 + 라벨 + "
              f"끝점 {len(sp.ends)}개, 숫자 좌표 안 씀)")
        return len(sp.images)

    @staticmethod
    def _add_refs(sp, g_img, o_img):
        """동그란 사진 · 올린 원본을 보낼 그림에 -> (동그란 사진 번호, 원본 번호)"""
        from PIL import Image
        gi = oi = None
        if g_img is not None:
            gg = g_img.convert("RGB").copy()
            gg.thumbnail((1536, 1536), Image.LANCZOS)
            sp.images.append(("worn_example.png", png_bytes(gg), "image/png"))
            gi = len(sp.images)
        if o_img:
            sp.images.append(o_img)
            oi = len(sp.images)
        if gi is None and oi is None:
            raise UserError(500, "장면에 참고할 동그란 사진도 원본 사진도 없어요.", "NO_SCENE_REFERENCE")
        return gi, oi

    @staticmethod
    def _worn_crops(sp, worn, ggeo):
        """손가락별 조각. 동그란 사진만 보낼 땐 조각마다 다른 손가락 손톱을 회색으로 덮어요 (옆 손톱 디자인이 끼지 않게)"""
        if not sp.strict:
            return guide_finger_crops(worn, ggeo, sp.tip_fingers)
        out = []
        for k in sp.tip_fingers:
            others = [o for o in ggeo if o != k]
            out += guide_finger_crops(hide_fingers(worn, ggeo, others) if others else worn, ggeo, [k])
        return out

    @staticmethod
    def _add_worn_crops(sp):
        """동그란 사진을 손가락별로 잘라 보내요 (장면 손톱 방향으로 돌려서) -> {손가락: 이미지 번호}"""
        crop_idx = {}
        worn, guide = sp.worn_sent, sp.guide
        if not ((sp.gi or sp.strict) and guide and sp.bn.get("guide_finger_crops", GUIDE_FINGER_CROPS)):
            return crop_idx
        ggeo = guide.get("geo") or {}
        sdirs = scene_dirs(sp.geo_all, sp.tip_fingers, sp.cw, sp.ch) if SCENE_PRETURN else {}
        for k, c in SceneMixin._worn_crops(sp, worn, ggeo):
            gg = ggeo.get(k)
            if k in sdirs and gg:        # 동그란 사진 속 손톱 방향 -> 장면 손톱 방향으로 돌려요
                gdx = (gg["tip"][0] - gg["base"][0]) * worn.width
                gdy = (gg["tip"][1] - gg["base"][1]) * worn.height
                if abs(gdx) + abs(gdy) >= 1:
                    c = turn_image(c, turn_deg(*sdirs[k]) - turn_deg(gdx, gdy))
            if sp.strict:                # 동그란 사진 전체 대신 이 조각만 보내요 -> 가이드 그림과 같은 글자로 짝
                c = mark_closeup(c, k)
                sp.closeups = {**getattr(sp, "closeups", {}), k: c}
            sp.images.append((f"worn_{FINGER_KEYS[k - 1]}.png", png_bytes(c), "image/png"))
            crop_idx[k] = len(sp.images)
        if crop_idx:
            print("  (동그란 사진을 손가락별로 잘라 보냄: " + ", ".join(
                f"{('엄지', '검지', '중지', '약지', '새끼')[k - 1]}=이미지{i}" for k, i in crop_idx.items()) + ")")
        return crop_idx

    @staticmethod
    def _append_tips(sp, sdirs):
        """팁 사진을 장면 손톱 방향으로 돌려 보낼 그림에 -> sp.tip_idx"""
        for k, t in zip(sp.tip_fingers, sp.tips):
            ti = tip_flat(t)
            if k in sdirs:               # 손톱 끝이 위인 팁 사진 -> 장면 손톱 방향으로 돌려요
                ti = turn_image(ti, turn_deg(*sdirs[k]), fill=TIP_BG_COLOR)
            sp.images.append((f"tip_{FINGER_KEYS[k - 1]}.png", png_bytes(ti), "image/png"))
            sp.tip_idx[k] = len(sp.images)

    @staticmethod
    def _add_tip_images(sp, analysis=None):
        """손가락별 원본 팁 사진 (디자인 디테일 기준) -> 프롬프트 덧붙임.
        장면 = 동그란 사진만(scene_design_from_guide)이면 보내지 않아요."""
        if sp.strict:
            print("  (장면 디자인 = 동그란 사진과 손가락별 조각만 - 원본 팁 · 세트 사진은 안 보냄)")
            return ""
        if not sp.send_tips:
            return ""
        sdirs = scene_dirs(sp.geo_all, sp.tip_fingers, sp.cw, sp.ch) if SCENE_PRETURN else {}
        SceneMixin._append_tips(sp, sdirs)
        text = scene_tip_detail_text(sp.tip_idx, f" (image {sp.gi})" if sp.gi else "", turned=bool(sdirs))
        if sdirs and sp.oi:
            text += PRETURN_ORIG_EN
        if sdirs:
            print("  (손가락별 팁 사진 · 동그란 사진 조각을 장면 손톱 방향대로 미리 돌려 보냄)")
        print("  (원본 팁을 손가락별로 보냄: " + ", ".join(
            f"{('엄지', '검지', '중지', '약지', '새끼')[k - 1]}=이미지{i}" for k, i in sp.tip_idx.items()) + ")")
        return text

    @staticmethod
    def _tip_names(sp):
        """프롬프트에서 손가락마다 디자인을 가리키는 이름"""
        tf, gi, oi = sp.tip_fingers, sp.gi, sp.oi
        if sp.tip_idx:
            return {k: f"image {sp.tip_idx[k]}" for k in tf if k in sp.tip_idx}
        if oi:
            return {k: f"tip {k} in image {oi}" for k in tf}
        return {k: (f"the {FINGERS[k - 1]}'s nail design in image {sp.crop_idx[k]}" if k in sp.crop_idx else
                    f"the {FINGERS[k - 1]}'s nail design in image {gi}") for k in tf}

    def _bg_tail_prompt(self, sp, analysis):
        """팁 길이 · 방향 · 옆모습 · 팁 모양 · 자연스러움 · 캐릭터 방향 (프롬프트 뒤쪽)"""
        prompt = ""
        if sp.bn.get("scene_tip_length", SCENE_TIP_LENGTH):
            lt = tip_length_text(sp.geo_all, sp.tip_fingers, sp.tips, sp.cw, sp.ch, guide_n=sp.ngi, ends=sp.ends)
            prompt += lt
            if lt:
                print("  (손가락별 팁 길이: " + ("가이드 그림의 끝점으로 알려 줌)" if sp.ngi else "숫자로 알려 줌)"))
        tnames = self._tip_names(sp)
        ot = orient_text(sp.geo_all, sp.tip_fingers, sp.cw, sp.ch, tnames, laid=False,
                         preturned=bool(SCENE_PRETURN and ((sp.send_tips and sp.tip_idx) or sp.crop_idx)))
        prompt += ot.replace("tip image", "close-up") if sp.strict else ot
        prompt += side_view_text(sp.geo_all, sp.tip_fingers, tnames)
        prompt += GUIDE_SHAPE_EN if sp.strict else tip_shape_text(analysis, sp.tips_all or sp.tips)
        if sp.pointed:
            prompt += POINTED_EN.format(shape=(analysis or {}).get("nail_shape", "").upper())
        return prompt

    def _bg_natural(self, sp, prompt, analysis):
        lvl = natural_level(self.a.settings)      # 자연스러움 레벨 (settings.yaml banner.natural_level)
        prompt = scene_natural_prompt(prompt, lvl, exact_extra=True)
        print(f"  (자연스러움 레벨 {lvl * 100:.0f}: " + ("정확히 복사" if lvl < 0.34 else "균형" if lvl < 0.67
                                                     else "자연스러움 최우선") + ")")
        both = sp.gi and sp.oi
        if sp.strict:
            run_note(**{"팁 끝 모양(luna)": (analysis or {}).get("nail_shape") or "unknown",
                        "장면 참고 비율(동그란:원본)": "동그란 사진 손가락별 조각만"})
            print("  (장면: 손톱에 붙이지 않고 참고만 - 동그란 사진 손가락별 조각만, 글자로 짝)")
            return add_look(prompt + GUIDE_ONLY_EN, self.a.settings)
        run_note(**{"팁 끝 모양(luna)": (analysis or {}).get("nail_shape") or "unknown",
                    "장면 참고 비율(동그란:원본)": f"{100 * sp.nat:.0f}:{100 * sp.r_orig:.0f}" if both else
                    ("동그란 사진만" if sp.gi else "원본만")})
        print("  (장면: 손톱에 붙이지 않고 참고만 - " + (f"동그란 사진 {sp.nat * 100:.0f}% : 원본 {sp.r_orig * 100:.0f}%"
                                                if both else "동그란 사진만" if sp.gi else "원본 사진만") + ")")
        prompt += character_dir_text(analysis, sp.tip_fingers) + zone_text(analysis, sp.tip_fingers)
        worn_refs = {k: f"the {FINGERS[k - 1]} nail in image {sp.crop_idx.get(k, sp.gi)}"
                     for k in sp.tip_fingers if sp.gi}
        tip_refs = {k: f"image {i}" for k, i in sp.tip_idx.items()}
        orn_o = sp.oi or getattr(sp, "orn_oi", None)          # 원본 세트 사진 (장식 모양 출처)
        prompt += ornament_text(analysis, sp.tip_fingers, tip_refs, worn_refs,
                                orig_ref=f"image {orn_o}" if orn_o else None)
        prompt += ornament_3d_text(analysis, sp.tip_fingers)   # 입체 묘사 + '정확히 복사' 예외 (장식 손가락만)
        prompt += ornament_source_text(analysis, sp.tip_fingers, f"image {orn_o}" if orn_o else None,
                                       f" (image {sp.gi}) and its close-ups" if sp.gi else "")
        prompt += hidden_refs_text(sp.hidden, f"image {sp.gi}" if sp.gi and sp.worn_sent is not sp.worn else None,
                                   f"image {orn_o}" if orn_o and sp.orig_grey else None)
        return add_look(prompt, self.a.settings)

    @staticmethod
    def _hide_hidden(sp, design, set_hide):
        """동그란 사진 JSON(reference)과 장면 JSON(nailhand)을 비교해, 장면에 안 보이는 손가락(예: 엄지)의 손톱을
        동그란 사진과 원본 세트 사진에서 회색으로 덮어 보내요 (settings.yaml banner.scene_hide_hidden).
        그 디자인을 장면 모델이 다른 손가락에 옮겨 그리지 않게. -> 장면에 보낼 원본 세트 사진"""
        n = len(sp.tips_all or [])
        sp.hidden = [k for k in range(1, n + 1) if k not in sp.tip_fingers]
        if not sp.hidden or not sp.bn.get("scene_hide_hidden", True):
            sp.hidden = []
            return design
        names = [("엄지", "검지", "중지", "약지", "새끼")[k - 1] for k in sp.hidden]
        if sp.worn is not None and sp.guide:
            sp.worn_sent = hide_fingers(sp.worn, sp.guide.get("geo"), sp.hidden)
        if set_hide is not None:
            try:
                grey = set_hide(sp.hidden)
            except Exception as e:           # 못 덮으면 원본 그대로 (예전과 같아요)
                print(f"  ! 원본 세트 사진에서 {names} 팁 덮기 실패 - 그대로 보내요: {e!r}")
                grey = None
            if grey is not None:
                design, sp.orig_grey = grey, True
        print(f"  (장면에 없는 손가락 {names}: 동그란 사진" + (" · 원본 세트 사진" if sp.orig_grey else "")
              + "에서 그 손톱을 회색으로 덮어 보냄 - 다른 손가락에 옮겨 그리지 않게)")
        return design

    @staticmethod
    def _add_ornament_original(sp, design, analysis):
        """입체 장식(비즈 · 큐빅 · 진주 · 참 · 캐릭터)이 있는 손가락이 장면에 보이면, 원본 세트 사진을 그 장식 모양 전용으로 보내요
        (settings.yaml banner.scene_ornament_original). 원본을 이미 보내면 그걸 써요. -> 이미지 번호 또는 None.
        나머지 디자인의 출처 규칙(scene_ref_text)은 바꾸지 않아요 - 장식 부분만 [팁 사진 + 원본], 동그란 사진은 자리만."""
        if sp.oi or design is None or sp.strict or not sp.bn.get("scene_ornament_original", True):
            return sp.oi
        hit = raised_fingers(analysis, sp.tip_fingers)
        o = original_set_image(design, 1.0) if hit else None
        if not o:
            return None
        sp.images.append(o)
        print(f"  (입체 장식 손가락 {[FINGERS[k - 1] for k in hit]}: 원본 세트 사진을 장식 모양 전용으로 보냄 = "
              f"이미지{len(sp.images)})")
        return len(sp.images)

    def _bg_auto_check(self, sp, refined, kw, prompt):
        """⑤ 자동 검수: 손가락 판정 + 색 차이 -> 후보 중 최선 -> 틀린 손가락만 다시 (settings.yaml banner.auto_check)
        -> (그림, 추가 비용 목록, 추가 ms, 검수 요약 또는 None)"""
        ac_cfg = auto_check_cfg(self.a.settings)
        if not (ac_cfg and sp.tips_all and sp.geo_all):
            return refined, [], 0, None
        try:
            return self._scene_auto_check(refined, kw, prompt, sp.cw, sp.ch, sp.tips_all, sp.tip_fingers, sp.geo_all[0],
                                          sp.ends, sp.tag, ac_cfg)
        except Exception as e:          # 검수가 실패해도 첫 결과로 계속 (보고서에 이유를 남겨요)
            import traceback
            why = getattr(e, "msg", None) or f"{type(e).__name__}: {e}"
            print(f"  ! 자동 검수 실패 - 첫 결과를 그대로 써요: {why}")
            traceback.print_exc()
            run_note(**{"자동 검수": f"오류: {str(why)[:120]}"})
            return refined, [], 0, None

    def _bg_save_debug(self, sp, refined, first_refined, out, ac_sum, prompt, analysis):
        if not self.a.settings["debug"]["save_images"]:
            return
        tips_all = sp.tips_all or []
        save_debug("scene_" + sp.tag, {"1_sent_scene": sp.canvas, "3_refined": refined, "5_result": out,
                                       **({"3_first_candidate": first_refined} if refined is not first_refined else {}),
                                       **((ac_sum or {}).get("_debug") or {}),
                                       **({"2_ref_worn_example": sp.worn} if sp.gi or sp.strict else {}),
                                       **{f"2_closeup_{k}": c for k, c in getattr(sp, "closeups", {}).items()},
                                       **{f"0_tip{f}": tp for f, tp in zip(range(1, len(tips_all) + 1), tips_all)}},
                   text=json.dumps({"mode": "guide_and_original", "prompt": prompt, "fingers": sp.tip_fingers,
                                    "analysis": analysis}, ensure_ascii=False, indent=1, default=str))

    def _bg_cost(self, sp, usage, kw, ms, analysis, g_usd, ac_extra, ac_ms, ac_sum):
        info = self.cost.record(usage, self.model, kw["quality"], kw.get("complexity"), f"{sp.cw}x{sp.ch}", ms / 1000,
                                "scene:" + sp.tag, analysis=self._bill(analysis))
        if g_usd:
            self._add_usd(info, g_usd)
        if ac_extra:                       # 자동 검수의 추가 후보 · 다시 그리기 비용도 이번 결과 비용에
            if info.get("usd") is not None:
                self._add_usd(info, sum(float(x.get("usd") or 0.0) for x in ac_extra))
            ms += ac_ms
        if ac_sum:
            info["auto_check"] = {k: v for k, v in ac_sum.items() if k != "_debug"}
        info["nail_extend"] = {"length": "tip", "shape": "tip", "ratio": 0.0}
        return info, ms

    def _bg_setup(self, scene, scene_id, tips, tip_fingers, tips_all, analysis, design):
        """캔버스 · 동그란 사진 · 참고 비율 준비 -> 상태(sp)"""
        from types import SimpleNamespace

        from PIL import Image
        cw, ch = self._canvas_wh()
        sc, padded = pad_to_ratio(scene.convert("RGB"), cw, ch)
        tag = os.path.splitext(os.path.basename(scene_id))[0]
        bn = self.a.settings["banner"]
        sp = SimpleNamespace(cw=cw, ch=ch, sc=sc, padded=padded, canvas=sc.resize((cw, ch), Image.LANCZOS), tag=tag, bn=bn,
                             side=self.hand_side(scene_id), pointed=is_pointed(analysis), tips=tips, tip_fingers=tip_fingers,
                             tips_all=tips_all, keep=[], geo_all=[], crop_idx={}, tip_idx={}, worn=None, guide=None, g_usd=0.0,
                             worn_sent=None, hidden=[], orig_grey=False,
                             send_tips=bool(tips) and bool(bn.get("scene_tip_images", SCENE_TIP_IMAGES)),
                             from_guide=bool(bn.get("scene_design_from_guide", SCENE_DESIGN_FROM_GUIDE)), strict=False)
        # ① 동그란 사진: 참조용 손 + 손가락별로 나눈 팁(엄지~새끼) + 올린 원본 (비율 = original_ratio)
        if tips_all:
            sp.worn, sp.guide, sp.g_usd = self._worn_guide(tips_all, sp.side, tag, analysis=analysis, design=design)
            sp.worn_sent = sp.worn
        # ② 장면: 손톱에 아무것도 붙이지 않고, [동그란 사진] + [올린 원본] 을 참고해 그려요
        #    비율 = original_ratio (원본 %, 나머지 동그란 사진) · 자연스러움 = natural_level
        sp.r_orig = orig_ratio(self.a.settings)
        sp.nat = 1.0 - sp.r_orig                         # 동그란 사진 비중
        return sp

    def _bg_refs(self, sp, g_img, o_img, design, analysis):
        """참고 그림 보내기 -> (보이는 손가락, 손가락별 짝 안내, 참고 설명).
        동그란 사진만이면 동그란 사진 전체는 안 보내고 손가락별 조각만 (그림 속 위치로 짝 맞추다 약지 디자인이 중지에 갔어요)"""
        side = "left" if sp.side == "left" else "right"
        if sp.strict:
            sp.gi, sp.oi = None, None
            sp.crop_idx = self._add_worn_crops(sp)
            sp.strict = bool(sp.crop_idx)
        if sp.strict:
            names, missing = closeup_fingers_text(sp.tip_fingers, sp.crop_idx)
            return names, missing, closeups_ref_text(side, sp.crop_idx)
        sp.gi, sp.oi = self._add_refs(sp, g_img, o_img)
        sp.orn_oi = self._add_ornament_original(sp, design, analysis)
        names, missing = scene_fingers_text(sp.tip_fingers, analysis, sp.gi, sp.oi)
        return names, missing, scene_ref_text(sp.gi, sp.oi, side, sp.nat if sp.gi and sp.oi else 0,
                                              tip_detail=sp.send_tips)

    def _bg_then_paste(self, scene, scene_id, tips, tip_fingers, hands, analysis, tips_all, desc, size, on_partial,
                       design=None, set_hide=None):
        """① 프로그램이 잘라 세운 팁을 nailhand JSON(손톱 끝/뿌리) 자리에 대략 얹어요 (어느 손가락에 어떤 팁 · 위아래 안내용)
        ② Image-2 가 그 사진 + 팁 하나씩 사진을 보고, 레퍼런스의 원래 손톱 모양 · 곡률 · 빛에 맞게 자연스럽게 녹여 다시 그려요
           (같은 호출에서 배경 · 음료도 바꿔요). 결과 = 모델이 다듬은 사진 그대로 (팁을 다시 붙이지 않아요)
        ③ 동그란 사진은 따로 만들어 마지막에 넣기만 해요"""
        from PIL import Image
        an = analysis or {}
        obj, drink_word = self._scene_obj(scene_id)
        drink, bg = self._drink_bg(an)
        extra = (f" Extra request from the customer (highest priority, but never about the nail designs): "
                 f"{desc.strip()[:300]}." if desc and desc.strip() else "")
        sp = self._bg_setup(scene, scene_id, tips, tip_fingers, tips_all, analysis, design)
        W0, H0 = scene.size
        W1, H1 = sp.sc.size
        ox, oy = (W1 - W0) // 2, (H1 - H0) // 2
        self._bg_geos(sp, hands, lambda x, y: ((x * W0 + ox) / W1, (y * H0 + oy) / H1), W0 / W1)
        design = self._hide_hidden(sp, design, set_hide)
        sp.strict = sp.from_guide and sp.worn_sent is not None     # 장면 = 동그란 사진만 (원본 사진은 아예 안 보내요)
        g_img = sp.worn_sent if sp.worn_sent is not None and (sp.nat > 0 or sp.strict) else None
        o_img = original_set_image(design, 1.0) if design is not None and not sp.strict and (
            sp.r_orig > 0 or g_img is None) else None
        sp.images = [("scene.png", png_bytes(sp.canvas), "image/png")]
        sp.ends = tip_end_points(sp.geo_all, tip_fingers, tips, sp.cw, sp.ch) \
            if sp.bn.get("scene_tip_length", SCENE_TIP_LENGTH) else []
        sp.ngi = self._add_guide_image(sp)
        names, missing, refs = self._bg_refs(sp, g_img, o_img, design, analysis)
        prompt = SCENE_FROM_GUIDE_PROMPT.format(
            obj=obj, refs=refs, fingers=names, missing=missing, drink_part=self._bg_drink_part(drink_word, drink),
            bg=bg.rstrip(".")) + extra
        if sp.padded:
            prompt += (" Image 1 was widened to a new frame by stretching its edge pixels; the new background must "
                       "fill the WHOLE frame naturally, with no stretched streaks, borders or bars.")
        if sp.ngi:
            prompt += NAIL_GUIDE_EN.format(n=sp.ngi)
        # 손가락 지도: 그림 속 위치가 아니라 JSON(장면 = nailhand/, 동그란 사진 = reference/)의 손가락 이름으로 짝 맞추기
        if not sp.strict:
            sp.crop_idx = self._add_worn_crops(sp)
        prompt += finger_map_text(sp.geo_all, (sp.guide or {}).get("geo") if sp.gi else None, tip_fingers, sp.gi,
                                  sp.crop_idx, guide_n=sp.ngi)
        prompt += self._add_tip_images(sp, analysis)
        prompt = self._bg_natural(sp, prompt + self._bg_tail_prompt(sp, analysis), analysis)
        kw = dict(model=self.model, prompt=prompt, n=1, size=f"{sp.cw}x{sp.ch}",
                  quality=QUALITY.get(int(size or 768), "medium"), image=sp.images)
        b64, usage, ms = self._draw(kw, on_partial)
        refined = Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB")
        if refined.size != (sp.cw, sp.ch):
            refined = refined.resize((sp.cw, sp.ch), Image.LANCZOS)
        first_refined = refined
        refined, ac_extra, ac_ms, ac_sum = self._bg_auto_check(sp, refined, kw, prompt)
        out = crop_to_ratio(refined)
        if sp.worn is not None and sp.bn.get("guide_inset", True):      # 동그란 사진: 위에서 만든 것을 넣기만
            out = self._with_inset(out, sp.worn, sp.guide, len(tips_all), sp.keep)
        self._bg_save_debug(sp, refined, first_refined, out, ac_sum, prompt, analysis)
        info, ms = self._bg_cost(sp, usage, kw, ms, analysis, sp.g_usd, ac_extra, ac_ms, ac_sum)
        print(f"  (장면 사진 · 팁 얹고 모델이 자연스럽게 다듬기 + 배경/음료) {scene_id} | 손가락 {tip_fingers} | {self.model} | "
              f"{sp.cw}x{sp.ch} | {ms / 1000:.1f}초 | {fmt_cost(info.get('usd'), info.get('krw'))}")
        return out, ms, info

    def _paste_scene(self, scene, scene_id, tips, tip_fingers, hands, analysis, all_tips=None):
        """팁 직접 붙이기 (이미지 모델 없음, 요금 없음): 레퍼런스 사진의 손톱 자리마다 그 손가락의 팁 사진을 그대로 붙여요.
        디자인 · 순서는 그대로 (1번 팁 = 엄지 ... 5번 = 새끼). 음료 색 · 배경은 레퍼런스 사진 그대로예요."""
        t0 = time.time()
        g_usd = 0.0
        out = scene.convert("RGB")
        keep = []
        for h in hands:
            out = paste_tips(out, h["geo"], tips, tip_fingers)
            keep += [p for k, g in h["geo"].items() if k in tip_fingers for p in geo_points(g)]
        out = frame_ratio(out, keep)
        if all_tips:       # 손톱 자리를 같은 방식으로 잘라/넓혀서 동그란 예시가 손톱을 가리지 않게
            import numpy as np
            from PIL import Image as _I
            from PIL import ImageDraw as _D
            mk = _I.new("RGB", scene.size, 0)
            dr = _D.Draw(mk)
            for x, y in keep:
                r = 0.02 * scene.width
                dr.ellipse((x * scene.width - r, y * scene.height - r, x * scene.width + r, y * scene.height + r),
                           fill=(255, 255, 255))
            a = np.asarray(frame_ratio(mk, keep).convert("L")) > 128
            ys, xs = np.nonzero(a)
            avoid = [(x / a.shape[1], y / a.shape[0]) for x, y in zip(xs[::40], ys[::40])]
            worn, guide, g_usd = self._worn_guide(all_tips, self.hand_side(scene_id),     # 동그란 사진도 모델이 자연스럽게 다듬어요
                                                  os.path.splitext(os.path.basename(scene_id))[0], analysis=analysis)
            out = self._with_inset(out, worn, guide, len(all_tips), avoid)
        ms = int((time.time() - t0) * 1000)
        tag = os.path.splitext(os.path.basename(scene_id))[0]
        if self.a.settings["debug"]["save_images"]:
            save_debug("scene_" + tag, {"1_sent_scene": scene, "5_result": out,
                                        **{f"0_tip{f}": t for f, t in zip(tip_fingers, tips)}},
                       text=json.dumps({"mode": "tip_paste", "fingers": tip_fingers, "analysis": analysis},
                                       ensure_ascii=False, indent=1, default=str))
        if analysis:
            entry = self.analysis_cache.get(analysis.get("key"), {})
            first = entry.pop("unbilled", False)
            analysis = dict(analysis, billed_usd=(analysis.get("usd") or 0.0) if first else 0.0)
        info = self.cost.record(None, "tip-paste", "-", None, f"{out.width}x{out.height}", ms / 1000,
                                "scene:" + tag, analysis=analysis)
        info["usd"] = float((analysis or {}).get("billed_usd") or 0.0) + g_usd       # 동그란 사진 모델 요금 + 이미지 생성 0원 + (첫 사용이면) 인식 비용
        info["krw"] = info["usd"] * self.cost.krw if self.cost.krw else None
        info["nail_extend"] = {"length": "tip", "shape": "tip", "ratio": 0.0}
        print(f"  (장면 사진 · 팁 직접 붙이기) {scene_id} | 손가락 {tip_fingers} | {out.width}x{out.height} | {ms / 1000:.1f}초 | 이미지 생성 없음")
        return out, ms, info

    @staticmethod
    def _nails_rule(analysis, nail_length, nail_shape, tip_images, settings):
        """손톱 길이 · 모양 지시 -> (지시 문장, 길이, 모양)"""
        n_len, n_shape, _, _ = nail_plan(analysis, nail_length, nail_shape, settings)
        own_shape = bool(tip_images) and nail_length in ("auto", "", None) and nail_shape in ("auto", "", None)
        if own_shape:      # 팁 세트 + 길이 · 모양 자동: 손톱마다 자기 팁 사진의 모양 · 길이 그대로 (디자인을 안 건드려요)
            return OWN_SHAPE_TIP_EN, "tip", "tip"
        if n_len in ("keep", "unknown") and n_shape in ("unknown",):
            return "Keep each nail's current length and shape.", n_len, n_shape
        return (f"Give every nail a {n_len.replace('_', ' ') if n_len not in ('keep', 'unknown') else 'natural'} "
                f"length and {n_shape if n_shape != 'unknown' else 'natural'} shape with a "
                f"{NAIL_TIP_EN.get(n_shape, 'natural')} free edge, and show the WHOLE design along the full nail "
                f"length; nails stay fully inside the picture."), n_len, n_shape

    @staticmethod
    def _visible_tips(scene, scene_id, hands, tips, tip_fingers, analysis=None):
        """레퍼런스에 보이는 손가락의 팁만 보내요 (안 보이는 손가락의 팁은 안 씀) -> (팁, 손가락)"""
        vis = set().union(*(h["nails"] for h in hands))
        small, r_ = thumb_too_small(hands[0].get("geo"), *scene.size)
        if small and 1 in vis and not tip_ornaments(analysis, (1,)):
            vis = vis - {1}
            print(f"  {scene_id}: 엄지 손톱이 다른 손톱의 {r_ * 100:.0f}% 크기라 엄지 디자인은 넣지 않아요")
            run_note(**{"엄지 제외(작은 엄지)": f"{r_ * 100:.0f}%"})
        keep = [k for k in tip_fingers if k in vis]
        if keep:
            tips, tip_fingers = [tips[k - 1] for k in keep], keep
        ko = ("엄지", "검지", "중지", "약지", "새끼")
        print(f"  {scene_id}: " + " / ".join(
            f"{'왼손' if h['side'] == 'left' else '오른손'} " + " ".join(ko[k - 1] for k in sorted(h["nails"]))
            for h in hands) + f" -> 팁 {', '.join(ko[k - 1] for k in tip_fingers)}")
        return tips, tip_fingers

    def _route_tips(self, scene, scene_id, tips, tip_fingers, hands, analysis, tips_all, desc, size, on_partial, orig_set,
                    set_hide=None):
        """손톱 끝 · 뿌리가 다 있으면 팁 직접 붙이기 / ①~⑤ 흐름으로 -> 결과 또는 None (이미지 모델이 손톱도 그려요)"""
        bn = self.a.settings["banner"]
        # 팁 직접 붙이기: 보이는 손톱마다 nail_positions.json 에 손톱 끝 · 뿌리가 있으면 이미지 모델 없이 팁 사진을 그대로 붙여요
        geo_ok = all(set(h["nails"]) <= set(h.get("geo") or {}) for h in hands)
        if bn.get("tip_paste", True):
            if geo_ok:
                return self._paste_scene(scene, scene_id, tips, tip_fingers, hands, analysis, all_tips=tips_all)
            print("  (nail_positions.json 에 손톱 끝 · 뿌리가 없는 손가락이 있어서 이번엔 이미지 모델이 그려요)")
        elif bn.get("tip_paste_after", True):
            if geo_ok:
                return self._bg_then_paste(scene, scene_id, tips, tip_fingers, hands, analysis, tips_all,
                                           desc, size, on_partial, design=orig_set, set_hide=set_hide)
            print("  (nail_positions.json 에 손톱 끝 · 뿌리가 없는 손가락이 있어서 이번엔 이미지 모델이 손톱도 그려요)")
        return None

    def _scene_prompt(self, scene_id, an, nails, tips, desc):
        if tips:            # 세트: 손가락별 지시는 사진 크기를 정한 뒤에 넣어요 (자리표시자)
            nails += " {tip_fingers}"
        else:
            if an.get("has_nails"):
                nails += f" The nail design in image 2: {an['design_en']}" \
                    + (f" Accent nails: {an['accent_nails']}." if an.get("accent_nails") else "") \
                    + (f" Finish: {an['finish']}." if an.get("finish") else "")
            nails += finger_text(an, self.hand_side(scene_id))
        obj, drink_word = self._scene_obj(scene_id)
        drink, bg = self._drink_bg(an, new=True)
        tmpl = SCENE_PROMPT
        if tips and not self.a.settings["banner"].get("tip_change_drink", True):
            tmpl = re.sub(r"\(2\) DRINK:.*?only its color and look change\. ", lambda m: SCENE_DRINK_KEEP, tmpl,
                          flags=re.S)
        return add_look(tmpl.format(obj=obj, drink_word=drink_word, drink=drink.rstrip("."), bg=bg.rstrip("."),
                                    nails=nails), self.a.settings) \
            + (f" Extra request from the customer (highest priority): {desc.strip()[:300]}." if desc and desc.strip() else "")

    def _fit_scene(self, scene, hands):
        """결과 비율과 많이 다른 레퍼런스는 손톱이 모두 들어가게 먼저 잘라요 (손톱 좌표도 같이 옮겨요)"""
        bn = self.a.settings["banner"]
        try:
            pad = float(bn.get("scene_crop_max_pad", SCENE_CROP_MAX_PAD))
        except (TypeError, ValueError):
            pad = SCENE_CROP_MAX_PAD
        scene2, hands2, note = fit_scene(scene, hands, *self._canvas_wh(), max(0.0, min(0.5, pad)))
        if note:
            print(f"  (장면 사진 맞추기) {note}")
            run_note(**{"장면 사진 자르기": note})
        return scene2, hands2

    @staticmethod
    def _moved_hands(hands, W0, H0, W1, H1):
        """넓힌 만큼 손톱 위치도 옮겨요"""
        ox, oy = (W1 - W0) // 2, (H1 - H0) // 2
        mv = lambda x, y: ((x * W0 + ox) / W1, (y * H0 + oy) / H1)
        return [{"side": h["side"], "nails": {k: mv(x, y) for k, (x, y) in h["nails"].items()},
                 "geo": {k: geo_move(g, mv) for k, g in (h.get("geo") or {}).items()}} for h in hands]

    def _worn_ref(self, scene_id, tips_all, analysis, orig_set):
        """참조용 손(reference)에 팁을 먼저 씌운 사진 -> (보낼 그림 또는 None, worn, guide, 요금)"""
        from PIL import Image
        bn = self.a.settings["banner"]
        if not (tips_all and (bn.get("tip_guide", True) or bn.get("guide_inset", True))):
            return None, None, None, 0.0
        worn, guide, g_usd = self._worn_guide(tips_all, self.hand_side(scene_id),
                                              os.path.splitext(os.path.basename(scene_id))[0], analysis=analysis,
                                              design=orig_set)
        gimg = None
        if worn is not None and bn.get("tip_guide", True):
            gimg = _nail_box(worn, guide["geo"], list(range(1, len(tips_all) + 1)), 0.12)
            gimg.thumbnail((1536, 1536), Image.LANCZOS)
        return gimg, worn, guide, g_usd

    @staticmethod
    def _tip_ref_images(design, tips, tip_fingers, hand0):
        """세트: 2번 이미지 = 손가락 배정표, 3번~ = 팁 하나씩. 한 장 디자인이면 그 사진 -> (2번 그림, 이름, 팁 그림들)"""
        from PIL import Image
        if not tips:
            ref = design.copy()
            ref.thumbnail((1024, 1024), Image.LANCZOS)
            return ref, "design.png", []
        ref = tip_chart(tips, fingers=tip_fingers, mirror=(hand0 == "left"))      # 왼손 = 새끼 ... 엄지
        ref.thumbnail((1536, 1536), Image.LANCZOS)
        return ref, "finger_chart.png", [(f"tip{f}_{FINGER_KEYS[f - 1]}.png", png_bytes(tip_flat(t)), "image/png")
                                         for f, t in zip(tip_fingers, tips)]

    def _scene_images(self, sc, prompt, an, scene_id, design, hand0):
        """보낼 그림 · 최종 프롬프트 -> (그림 목록, 프롬프트, 2번 그림)"""
        canvas, fmap, tips, tip_fingers = sc.canvas, sc.fmap, sc.tips, sc.tip_fingers
        fmap_img = [("finger_map.png", png_bytes(fmap), "image/png")] if fmap is not None else []
        if sc.gimg is not None:      # 팁 사진은 보내지 않고, 팁을 씌운 참조용 손만 보고 레퍼런스 손톱에 씌워요
            prompt = prompt.replace(OWN_SHAPE_TIP_EN, OWN_SHAPE_WORN_EN)
            prompt = prompt.replace("{tip_fingers}", worn_text(tip_fingers, sc.guide["geo"], sc.hands_c,
                                                               3 if fmap is not None else None))
            prompt += ornament_text(an, tip_fingers, {}, {k: "the matching nail in image 2" for k in tip_fingers})
            prompt += zone_text(an, tip_fingers)
            print(f"  (팁 사진 대신 팁 씌운 참조용 손을 보고 씌워요: {os.path.basename(sc.guide['path'])})")
            return ([("scene.png", png_bytes(canvas), "image/png"),
                     ("worn_reference.png", png_bytes(sc.gimg), "image/png")] + fmap_img), prompt, sc.gimg
        if tips:            # 세트: 팁 사진이 정답이에요. 틀릴 수 있는 전체 요약 글은 보내지 않아요
            prompt = prompt.replace("{tip_fingers}", finger_text(
                an, self.hand_side(scene_id), first_tip_image=3, tip_fingers=tip_fingers, ref_hands=sc.hands_c,
                map_image=(3 + len(tips)) if fmap is not None else None, mirror=(hand0 == "left")))
            prompt += ornament_text(an, tip_fingers, {k: f"image {i}" for i, k in enumerate(tip_fingers, 3)})
            prompt += zone_text(an, tip_fingers)
        ref, ref_name, tip_imgs = self._tip_ref_images(design, tips, tip_fingers, hand0)
        return ([("scene.png", png_bytes(canvas), "image/png"), (ref_name, png_bytes(ref), "image/png")]
                + tip_imgs + fmap_img), prompt, ref

    def _scene_assign(self, scene_id, tip_images):
        """잘라낸 팁 사진(세트의 왼쪽 -> 오른쪽) -> 손가락 순서: 오른손 · 왼손 모두 1번 = 엄지 ... 5번 = 새끼 (뒤집지 않아요)"""
        hand0 = self.hand_side(scene_id)
        tips_all = tips_by_finger(tip_images, hand0)      # 동그란 예시 · 참조용 손에도 같은 순서
        if tips_all:
            print("  팁 배정 (" + ("왼손: 1번 엄지 · 2번 검지 · 3번 중지 · 4번 약지 · 5번 새끼 (손에서는 5 새끼 · 4 약지 · "
                                  "3 중지 · 2 검지 · 1 엄지 순으로 놓임)" if hand0 == "left"
                                  else "오른손: 세트 왼쪽부터 엄지 · 검지 · 중지 · 약지 · 새끼") + ")")
        return hand0, tips_all

    def _generate_scene(self, scene, design, desc, size, scene_id, analysis, on_partial, nail_length, nail_shape,
                        tip_images=None, set_image=None, set_hide=None):
        from types import SimpleNamespace

        from PIL import Image
        orig_set = set_image if set_image is not None else design     # 팁 세트 원본 (잘리지 않은 세트 사진 전체)
        an = analysis or {}
        nails, n_len, n_shape = self._nails_rule(analysis, nail_length, nail_shape, tip_images, self.a.settings)
        hand0, tips_all = self._scene_assign(scene_id, tip_images)
        tips = list(tips_all)                              # tips[k] = (k+1)번 손가락 (1=엄지 ... 5=새끼)
        tip_fingers = list(range(1, len(tips) + 1))
        hands = self.ref_hands(scene_id) if tips else None     # 레퍼런스에서 인식한 손·손가락
        if hands:
            scene, hands = self._fit_scene(scene, hands)
            tips, tip_fingers = self._visible_tips(scene, scene_id, hands, tips, tip_fingers, an)
            done = self._route_tips(scene, scene_id, tips, tip_fingers, hands, analysis, tips_all, desc, size,
                                    on_partial, orig_set, set_hide)
            if done is not None:
                return done
        prompt = self._scene_prompt(scene_id, an, nails, tips, desc)
        # 결과는 항상 4:5 -> 장면 사진을 자르지 않고 가장자리를 넓혀 4:5(정해진 크기 모델은 그 크기 비율)로 맞춰 보내요
        cw, ch = self._canvas_wh()
        W0, H0 = scene.size
        scene, padded = pad_to_ratio(scene, cw, ch)
        if padded:
            prompt += (" Image 1 was widened to a new frame by stretching its edge pixels; the new background must "
                       "fill the WHOLE frame naturally, with no stretched streaks, borders or bars.")
        hands_c = self._moved_hands(hands, W0, H0, *scene.size) if hands else None
        canvas = scene.resize((cw, ch), Image.LANCZOS)
        gimg, worn, guide, g_usd = self._worn_ref(scene_id, tips_all, analysis, orig_set)
        sc = SimpleNamespace(canvas=canvas, fmap=finger_map(canvas, hands_c, set(tip_fingers)) if hands_c else None,
                             tips=tips, tip_fingers=tip_fingers, hands_c=hands_c, gimg=gimg, guide=guide)
        images, prompt, ref = self._scene_images(sc, prompt, an, scene_id, design, hand0)
        kw = dict(model=self.model, prompt=prompt, n=1, size=f"{cw}x{ch}",
                  quality=QUALITY.get(int(size or 768), "medium"), image=images)
        b64, usage, ms = self._draw(kw, on_partial)
        out = crop_to_ratio(Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB"))
        if tips_all:
            av = [p for h in (hands_c or []) for p in h["nails"].values()]
            out = self._with_inset(out, worn, guide, len(tips_all), av)
        tag = os.path.splitext(os.path.basename(scene_id))[0]
        if self.a.settings["debug"]["save_images"]:
            save_debug("scene_" + tag, {"0_design_ref": ref, "1_sent_scene": canvas, "5_result": out,
                                        **({"1_finger_map": sc.fmap} if sc.fmap is not None else {}),
                                        **({"1_worn_reference": worn} if worn is not None else {}),
                                        **({} if gimg is not None else {f"0_tip{f}": t for f, t in zip(tip_fingers, tips)})},
                       text=json.dumps({"prompt": prompt, "analysis": analysis}, ensure_ascii=False, indent=1, default=str))
        info = self.cost.record(usage, self.model, kw["quality"], kw.get("complexity"), f"{cw}x{ch}", ms / 1000,
                                "scene:" + tag, analysis=self._bill(analysis))
        if g_usd:          # 참조용 손에 팁 씌운 요금도 합쳐요
            self._add_usd(info, g_usd)
        info["nail_extend"] = {"length": n_len, "shape": n_shape, "ratio": 0.0}
        print(f"  (장면 사진) {scene_id} | {self.model} | {cw}x{ch} | {ms / 1000:.1f}초 | {fmt_cost(info.get('usd'), info.get('krw'))}")
        return out, ms, info
