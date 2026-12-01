"""이미지 모델(Image-2, images.edit) 호출: nailhand 장면 사진의 손톱을 팁 세트 디자인으로 + 음료 색 · 배경 바꾸기.
OpenAIModel 이 이 기능을 물려받아요 (self.client · self.cost · self.a · luna_place 를 씀)."""
import base64
import io
import json
import os
import time

import openai
from PIL import Image

from nailshot.config import FINGER_KEYS, FINGERS, OUTPUT_RATIO, QUALITY, UserError, nail_length_shape, save_debug
from nailshot.cost import fmt_cost
from nailshot.fingers import finger_map, finger_text, tips_by_finger
from nailshot.geometry import geo_move, geo_points, orient_text, side_view_text
from nailshot.images import canvas_size, crop_to_ratio, pad_to_ratio, png_bytes
from nailshot.paste import _nail_box, add_guide_inset, guide_paste, tip_flat
from nailshot.prompt_text import (POINTED_LEN_RANGE, guide_natural_level, guide_orig_ratio, is_pointed, natural_level,
                                  orig_ratio, original_set_image, original_set_text, pointed_text, rough_soft,
                                  scene_fingers_text, scene_natural_prompt, scene_object, scene_ref_text,
                                  tip_shape_text)
from nailshot.prompts_image import (GUIDE_NATURAL_EN, GUIDE_STRICT_EN, NAIL_ART_KEEP_EN, NAIL_TIP_EN,
                                    OUTLINE_FOLLOW_EN, OUTLINE_KEEP_LEN_EN, OWN_SHAPE_TIP_EN, POINTED_EN,
                                    SCENE_FROM_GUIDE_PROMPT, SCENE_NATURAL_MID_EN, SCENE_PROMPT, TIP_LENGTH_EN,
                                    WORN_GUIDE_PROMPT)
from nailshot.tip_chart import tip_chart

PADDED_EN = (" Image 1 was widened to a new frame by stretching its edge pixels; the new background must "
             "fill the WHOLE frame naturally, with no stretched streaks, borders or bars.")
FINGER_KO = ("엄지", "검지", "중지", "약지", "새끼")


class _RetryFixedSize(Exception):
    """모델이 원하는 크기(WxH)를 거절했을 때 정해진 크기로 다시 보내기 위한 신호."""


def _decode(b64):
    return Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB")


def _preview(on_partial):
    def preview(b64, idx):
        try:
            on_partial(_decode(b64), idx)
        except Exception as e:
            print("  미리보기 실패:", e)
    return preview


def _level_name(lvl):
    return "정확히 복사" if lvl < 0.34 else "균형" if lvl < 0.67 else "자연스러움 최우선"


def _drink_and_bg(an, fallback_nails):
    """인식 결과 -> (음료 색, 배경) 지시. 없으면 디자인 설명에 맞추라고 해요."""
    design_hint = (an.get("design_en") or "").strip()[:400]     # luna 가 인식한 팁 디자인 (음료 · 배경 고르는 데만)
    drink = (an.get("scene_drink_en") or "").strip() or (
        f"a color that harmonizes with this nail design: {design_hint}" if design_hint
        else f"a color that harmonizes with the {fallback_nails[0]}")
    bg = (an.get("scene_background_en") or "").strip() or (
        f"a new softly blurred background whose colors and mood match this nail design: {design_hint}" if design_hint
        else f"a new softly blurred background{fallback_nails[1]}")
    return drink, bg


def _extra(desc, note=""):
    return (f" Extra request from the customer (highest priority{note}): {desc.strip()[:300]}."
            if desc and desc.strip() else "")


def _user_error(e):
    """OpenAI 오류 -> 사용자에게 보여 줄 UserError (모르는 오류는 None)"""
    if isinstance(e, openai.AuthenticationError):
        return UserError(500, "OpenAI API 키가 올바르지 않아요 (.env 확인)", "UPSTREAM_AUTH")
    if isinstance(e, openai.RateLimitError):
        return UserError(429, "OpenAI 사용량/요금 한도에 걸렸어요. 잠시 후 다시 시도하거나 결제 한도를 확인하세요.",
                         "RATE_LIMITED")
    if isinstance(e, openai.BadRequestError):
        msg = getattr(e, "message", str(e))
        if "safety" in msg.lower() or "moderation" in msg.lower():
            return UserError(400, "OpenAI 안전 필터에 걸린 사진이에요. 다른 디자인 사진으로 시도해 주세요.", "CONTENT_POLICY")
        return UserError(400, f"OpenAI 요청 오류: {msg[:200]}", "UPSTREAM_BAD_REQUEST")
    if isinstance(e, (openai.APITimeoutError, openai.APIConnectionError)):
        return UserError(504, "OpenAI 서버에 연결하지 못했어요. 인터넷 연결을 확인하고 다시 시도하세요.", "UPSTREAM_TIMEOUT")
    return None


class SceneMixin:
    def flex_size(self):
        """원하는 크기(WxH)로 그릴 수 있는 모델인지 (gpt-image-2, 2.5 계열)."""
        m = self.model
        return not self.no_flex_size and (m == "gpt-image-2" or m.startswith("gpt-image-2-") or m.startswith("gpt-image-2.5"))

    # ------------------------------------------------------------------ images.edit 호출
    def _edit_once(self, kw, on_partial_b64):
        r = self.client.images.edit(**kw)
        if not kw.get("stream"):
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

    def _drop_rejected(self, kw, e):
        """이 모델이 받지 않는 옵션은 빼고 (다음부터는 안 보냄) True. 뺄 게 없으면 False."""
        msg = (getattr(e, "message", "") or str(e)).lower()
        if self.flex_size() and "size" in msg:
            raise _RetryFixedSize() from e
        bad = [k for k in ("complexity", "input_fidelity", "output_compression", "output_format",
                           "partial_images") if k in kw and k in msg]
        if "partial_images" in bad or ("stream" in msg and kw.get("stream")):
            kw.pop("stream", None)
            kw.pop("partial_images", None)
            self.dropped.update({"stream", "partial_images"})
            bad = [b for b in bad if b != "partial_images"]
        elif not bad:
            return False
        for k in bad:
            kw.pop(k, None)
            self.dropped.add(k)
        print(f"  ! {self.model} 가 받지 않는 옵션을 빼고 다시 보내요: {msg[:120]}")
        return True

    def _image_call(self, kw, on_partial_b64=None):
        """OpenAI images.edit 호출 -> (b64, usage, ms).
        받지 않는 옵션은 빼고 한 번 더 보내고, 오류는 사용자에게 보여 줄 UserError 로 바꿔요."""
        t0 = time.time()
        with self.slots:
            try:
                try:
                    b64, usage = self._edit_once(kw, on_partial_b64)
                except openai.BadRequestError as e:
                    if not self._drop_rejected(kw, e):
                        raise
                    t0 = time.time()
                    b64, usage = self._edit_once(kw, on_partial_b64)
            except openai.OpenAIError as e:
                ue = _user_error(e)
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

    def _scene_canvas(self):
        """장면 결과 크기 (항상 4:5). 장면 전체를 그리니 조금 크게 (손톱이 작아지지 않게)"""
        rw, rh = OUTPUT_RATIO
        if self.flex_size():
            L = int(self.a.settings["request"]["canvas_long_side"]) * 5 // 4
            return max(256, round(L * rw / rh / 16) * 16), max(256, round(L / 16) * 16)
        return canvas_size(rw, rh)

    def _scene_call(self, prompt, images, size, cw, ch, on_partial):
        stream = bool(on_partial) and int(self.a.settings["request"]["partial_images"]) > 0
        kw = dict(model=self.model, prompt=prompt, n=1, size=f"{cw}x{ch}",
                  quality=QUALITY.get(int(size or 768), "medium"), image=images)
        self._image_options(kw, stream)
        b64, usage, ms = self._image_call(kw, _preview(on_partial) if stream else None)
        return _decode(b64), usage, ms, kw

    def _scene_info(self, usage, kw, ms, tag, analysis, g_usd, extend):
        """비용 기록 -> 결과 info. 인식 비용은 이 사진을 처음 쓸 때만 더해요."""
        if analysis:
            entry = self.analysis_cache.get(analysis.get("key"), {})
            first = entry.pop("unbilled", False)
            analysis = dict(analysis, billed_usd=(analysis.get("usd") or 0.0) if first else 0.0)
        info = self.cost.record(usage, self.model, kw["quality"], kw.get("complexity"), kw["size"], ms / 1000,
                                "scene:" + tag, analysis=analysis)
        if g_usd:          # 참조용 손에 팁 씌운 요금도 합쳐요
            info["usd"] = float(info.get("usd") or 0.0) + g_usd
            info["krw"] = self.cost.krw_of(info["usd"])
        info["nail_extend"] = extend
        return info

    # ------------------------------------------------------------------ 동그란 사진 (참조용 손에 팁 씌우기)
    def _with_inset(self, out, worn, guide, n_tips, avoid):
        """결과 사진 아래 빈 곳에 팁을 씌운 참조용 손(worn)을 동그랗게 넣어요."""
        if worn is None or not guide:
            return out
        try:
            sq = _nail_box(worn, guide["geo"], list(range(1, n_tips + 1)), 0.18, square=True)
            print(f"  (동그란 참조 사진 넣음: {os.path.basename(guide['path'])})")
            return add_guide_inset(out, sq, avoid)
        except Exception as e:
            print(f"  ! 동그란 참조 사진을 넣지 못했어요: {type(e).__name__}: {e}")
            return out

    def _worn_prompt(self, side, fingers, geo_p, cw, ch, analysis, tips, orig, ratio):
        names = ", ".join(f"image {i + 2} = tip {k} ({FINGERS[k - 1]})" for i, k in enumerate(fingers))
        prompt = WORN_GUIDE_PROMPT.format(side="left" if side == "left" else "right", names=names)
        g_lvl = guide_natural_level(self.a.settings)     # settings.yaml banner.guide_natural_level
        g_tier = 0 if g_lvl < 0.34 else 1 if g_lvl < 0.67 else 2
        if g_tier >= 1:                # 균형 이상: '디자인 절대 바꾸지 마' 문장을 빼요
            for s in GUIDE_STRICT_EN:
                prompt = prompt.replace(s, "")
        labels = {k: f"image {i + 2}" for i, k in enumerate(fingers)}
        prompt += orient_text([geo_p], fingers, cw, ch, labels) + ("" if g_tier == 2 else NAIL_ART_KEEP_EN)
        prompt = prompt.replace(OUTLINE_FOLLOW_EN, OUTLINE_KEEP_LEN_EN) + TIP_LENGTH_EN
        prompt += side_view_text([geo_p], fingers, labels)
        prompt += tip_shape_text(analysis, tips) + pointed_text(analysis, fingers)
        if orig:
            prompt += original_set_text(len(fingers) + 2, ratio)
        prompt += (SCENE_NATURAL_MID_EN, GUIDE_NATURAL_EN)[g_tier - 1] if g_tier else ""
        return prompt

    def _worn_once(self, start, guide, tips, fingers, side, analysis, design):
        """참조용 손에 팁 씌우기 Image-2 호출 1번 -> (사진, info, kw). 크기를 거절하면 _RetryFixedSize."""
        W0, H0 = start.size
        if self.flex_size():
            cw = 1024
            ch = max(256, round(cw * H0 / W0 / 16) * 16)
        else:
            cw, ch = canvas_size(W0, H0)
        img, _ = pad_to_ratio(start, cw, ch)
        ox, oy = (img.width - W0) // 2, (img.height - H0) // 2
        geo_p = {k: geo_move(g, lambda x, y: ((x * W0 + ox) / img.width, (y * H0 + oy) / img.height))
                 for k, g in guide["geo"].items()}
        ratio = guide_orig_ratio(self.a.settings)  # 동그란 사진 원본 비율 (settings.yaml guide_original_ratio)
        orig = original_set_image(design, ratio)   # 올린 팁 세트 원본 -> 원본을 보고 다듬어 그려요
        prompt = self._worn_prompt(side, fingers, geo_p, cw, ch, analysis, tips, orig, ratio)
        q = str(self.a.settings["banner"].get("guide_quality") or "low")     # 동그란 사진 = 빠르게(저렴한 품질)
        kw = dict(model=self.model, prompt=prompt, n=1, size=f"{cw}x{ch}", quality=q,
                  image=[("hand.png", png_bytes(img.resize((cw, ch), Image.LANCZOS)), "image/png")]
                  + [(f"tip{k}_{FINGER_KEYS[k - 1]}.png", png_bytes(tip_flat(t)), "image/png")
                     for k, t in zip(fingers, tips)] + ([orig] if orig else []))
        self._image_options(kw, False)
        b64, usage, ms = self._image_call(kw)
        out = _decode(b64).resize(img.size, Image.LANCZOS).crop((ox, oy, ox + W0, oy + H0))
        return out, usage, ms, kw

    def _worn_guide(self, tips, side, tag="", analysis=None, design=None):
        """참조용 손(왼손 레퍼런스 -> guide_left, 오른손 -> guide_right)에 팁을 엄지~새끼 순서 · 방향대로 씌워요.
        팁을 먼저 손톱 자리에 흐리게 붙인 그림을 Image-2 가 올린 원본(design)을 보며 자연스럽게 다듬어요.
        -> (씌운 사진, guide, 요금 usd). 참조용 손이 없으면 (None, None, 0). 모델이 실패하면 붙인 그림 그대로 (요금 0)."""
        guide = self.guides.get("left" if side == "left" else "right")
        if not guide or not tips:
            return None, None, 0.0
        fingers = list(range(1, len(tips) + 1))
        pointed = is_pointed(analysis)
        len_range = POINTED_LEN_RANGE if pointed else None
        if pointed:                # 뾰족한 팁: 참조용 손도 luna 가 자리를 고쳐요
            geo, _ = self.luna_place(Image.open(guide["path"]), guide["geo"], fingers, "동그란 사진")
            guide = dict(guide, geo=geo)      # 실제로 팁을 붙인 자리
        start = guide_paste(guide, tips, fingers, len_range=len_range, geo=guide["geo"],
                            soft=rough_soft(fingers, guide_orig_ratio(self.a.settings)))
        g_lvl = guide_natural_level(self.a.settings)
        print(f"  (동그란 사진 자연스러움 레벨 {g_lvl * 100:.0f}: {_level_name(g_lvl)})")
        for _attempt in (0, 1):
            try:
                out, usage, ms, kw = self._worn_once(start, guide, tips, fingers, side, analysis, design)
            except _RetryFixedSize:
                self.no_flex_size = True
                continue
            except Exception as e:
                print(f"  ! 참조용 손에 팁 씌우기 실패 - 붙인 그림을 그대로 써요: {type(e).__name__}: {e}")
                break
            info = self.cost.record(usage, self.model, kw["quality"], kw.get("complexity"), kw["size"], ms / 1000,
                                    "guide:" + tag)
            print(f"  (참조용 손에 팁 씌움) {os.path.basename(guide['path'])} | {self.model} {kw['quality']} | "
                  f"{kw['size']} | {ms / 1000:.1f}초 | {fmt_cost(info.get('usd'), info.get('krw'))}")
            if self.a.settings["debug"]["save_images"]:
                save_debug("guide_" + (tag or "hand"), {"0_paste_start": start, "5_worn": out}, text=kw["prompt"])
            return out, guide, float(info.get("usd") or 0.0)
        # 모델이 실패해서 붙인 그림을 그대로 쓸 때는 진하게 다시 붙여요
        return guide_paste(guide, tips, fingers, len_range=len_range, geo=guide["geo"]), guide, 0.0

    # ------------------------------------------------------------------ 장면 사진
    def generate_scene(self, scene, design, desc="", size=None, scene_id="", analysis=None, on_partial=None,
                       nail_length="auto", nail_shape="auto", tip_images=None, set_image=None):
        args = (scene, design, desc, size, scene_id, analysis, on_partial, nail_length, nail_shape, tip_images, set_image)
        try:
            return self._generate_scene(*args)
        except _RetryFixedSize:
            self.no_flex_size = True
            return self._generate_scene(*args)

    def _scene_category(self, scene_id):
        return next((s["category"] for s in self.scene_hands if s["id"] == scene_id), scene_id.split("/")[0])

    def _visible_tips(self, scene_id, hands, tips):
        """레퍼런스에 보이는 손가락의 팁만 보내요 (안 보이는 손가락의 팁은 안 씀) -> (팁, 손가락 번호)"""
        tip_fingers = list(range(1, len(tips) + 1))
        vis = set().union(*(h["nails"] for h in hands))
        keep = [k for k in tip_fingers if k in vis]
        if keep:
            tips, tip_fingers = [tips[k - 1] for k in keep], keep
        print(f"  {scene_id}: " + " / ".join(
            f"{'왼손' if h['side'] == 'left' else '오른손'} " + " ".join(FINGER_KO[k - 1] for k in sorted(h["nails"]))
            for h in hands) + f" -> 팁 {', '.join(FINGER_KO[k - 1] for k in tip_fingers)}")
        return tips, tip_fingers

    def _generate_scene(self, scene, design, desc, size, scene_id, analysis, on_partial, nail_length, nail_shape,
                        tip_images=None, set_image=None):
        orig_set = set_image if set_image is not None else design     # 팁 세트 원본 (잘리지 않은 세트 사진 전체)
        side = self.hand_side(scene_id)
        # 잘라낸 팁 사진(세트의 왼쪽 -> 오른쪽) -> 손가락 순서: 오른손 · 왼손 모두 1번 = 엄지 ... 5번 = 새끼
        tips_all = tips_by_finger(tip_images, side)
        if tips_all:
            print("  팁 배정 (" + ("왼손: 1번 엄지 · 2번 검지 · 3번 중지 · 4번 약지 · 5번 새끼 (손에서는 5 새끼 · 4 약지 · "
                                  "3 중지 · 2 검지 · 1 엄지 순으로 놓임)" if side == "left"
                                  else "오른손: 세트 왼쪽부터 엄지 · 검지 · 중지 · 약지 · 새끼") + ")")
        hands = self.ref_hands(scene_id) if tips_all else None     # 레퍼런스에서 인식한 손·손가락
        tips, tip_fingers = list(tips_all), list(range(1, len(tips_all) + 1))
        if hands:
            tips, tip_fingers = self._visible_tips(scene_id, hands, tips)
            # 보이는 손톱마다 nail_positions.json 에 손톱 끝 · 뿌리가 있으면: 동그란 사진 + 원본을 참고해 그려요
            if all(set(h["nails"]) <= set(h.get("geo") or {}) for h in hands):
                return self._scene_from_guide(scene, scene_id, tips, tip_fingers, hands, analysis, tips_all, desc,
                                              size, on_partial, orig_set)
            print("  (nail_positions.json 에 손톱 끝 · 뿌리가 없는 손가락이 있어서 이번엔 이미지 모델이 손톱도 그려요)")
        own_shape = bool(tip_images) and nail_length in ("auto", "", None) and nail_shape in ("auto", "", None)
        return self._scene_plain(scene, design, scene_id, tips, tip_fingers, hands, analysis, tips_all, desc, size,
                                 on_partial, orig_set, (nail_length, nail_shape, own_shape))

    # ------------------------------------------------------------------ 장면: 동그란 사진 + 원본을 참고해 그리기
    def _scene_refs(self, worn, design):
        """장면에 같이 보낼 참고 사진 -> (images, 동그란 사진 번호, 원본 번호, 동그란 사진 비중, 원본 비율)"""
        r_orig = orig_ratio(self.a.settings)
        nat = 1.0 - r_orig                         # 동그란 사진 비중
        g_img = worn if worn is not None and nat > 0 else None
        o_img = original_set_image(design, 1.0) if r_orig > 0 or g_img is None else None
        images, gi, oi = [], None, None
        if g_img is not None:
            gg = g_img.convert("RGB").copy()
            gg.thumbnail((1536, 1536), Image.LANCZOS)
            images.append(("worn_example.png", png_bytes(gg), "image/png"))
            gi = len(images) + 1
        if o_img:
            images.append(o_img)
            oi = len(images) + 1
        if gi is None and oi is None:
            raise UserError(500, "장면에 참고할 동그란 사진도 원본 사진도 없어요.", "NO_SCENE_REFERENCE")
        return images, gi, oi, nat, r_orig

    def _scene_geo(self, hands, canvas, mv, scale, tip_fingers, pointed):
        """손톱 방향(nailhand JSON)을 넓힌 사진 좌표로 -> (모든 손의 geo, 동그란 사진이 피할 점)"""
        keep, geo_all = [], []
        for h in hands:
            geo_c = {k: geo_move(g, mv, scale) for k, g in (h.get("geo") or {}).items()}
            if pointed:            # 뾰족한 팁: luna 가 큐티클 · 손가락 방향을 다시 봐서 자리를 고쳐요
                geo_c, _ = self.luna_place(canvas, geo_c, tip_fingers, "장면")
            keep += [p for k, g in geo_c.items() if k in tip_fingers for p in geo_points(g)]
            geo_all.append(geo_c)
        return geo_all, keep

    def _guide_prompt(self, scene_id, side, an, refs, tip_fingers, desc):
        _, gi, oi, nat, _ = refs
        obj, drink_word = scene_object(self._scene_category(scene_id))
        drink, bg = _drink_and_bg(an, ("nail colors", ""))
        drink_part = (f"(2) DRINK: change the color of the {drink_word} to: {drink.rstrip('.')}. Keep the same glass/cup/"
                      "bottle shape, liquid level, garnish position, bubbles, foam, reflections and refraction - only "
                      "its color and look change. ")
        names, missing = scene_fingers_text(tip_fingers, an, gi, oi)
        return SCENE_FROM_GUIDE_PROMPT.format(
            obj=obj, refs=scene_ref_text(gi, oi, "left" if side == "left" else "right", nat if gi and oi else 0),
            fingers=names, missing=missing, drink_part=drink_part, bg=bg.rstrip(".")) \
            + _extra(desc, ", but never about the nail designs")

    def _scene_from_guide(self, scene, scene_id, tips, tip_fingers, hands, analysis, tips_all, desc, size, on_partial,
                          design):
        """장면 사진의 손톱에는 아무것도 붙이지 않고, Image-2 가 [동그란 사진] + [올린 원본] 을 참고해
        같은 손가락끼리 손톱을 그려요 (같은 호출에서 배경 · 음료도 바꿔요). 동그란 사진은 결과에 넣기만 해요."""
        an = analysis or {}
        cw, ch = self._scene_canvas()
        W0, H0 = scene.size
        sc, padded = pad_to_ratio(scene.convert("RGB"), cw, ch)
        W1, H1 = sc.size
        ox, oy = (W1 - W0) // 2, (H1 - H0) // 2
        canvas = sc.resize((cw, ch), Image.LANCZOS)
        pointed = is_pointed(analysis)
        tag = os.path.splitext(os.path.basename(scene_id))[0]
        side = self.hand_side(scene_id)
        worn, guide, g_usd = self._worn_guide(tips_all, side, tag, analysis=analysis, design=design)
        refs = self._scene_refs(worn, design)
        images, gi, oi, nat, r_orig = refs
        prompt = self._guide_prompt(scene_id, side, an, refs, tip_fingers, desc) + (PADDED_EN if padded else "")
        geo_all, keep = self._scene_geo(hands, canvas, lambda x, y: ((x * W0 + ox) / W1, (y * H0 + oy) / H1),
                                        W0 / W1, tip_fingers, pointed)
        tnames = ({k: f"tip {k} in image {oi}" for k in tip_fingers} if oi else
                  {k: f"the {FINGERS[k - 1]}'s nail design in image {gi}" for k in tip_fingers})
        prompt += orient_text(geo_all, tip_fingers, cw, ch, tnames, laid=False)
        prompt += side_view_text(geo_all, tip_fingers, tnames)
        prompt += tip_shape_text(analysis, tips_all or tips)
        if pointed:
            prompt += POINTED_EN.format(shape=an.get("nail_shape", "").upper())
        lvl = natural_level(self.a.settings)      # 자연스러움 레벨 (settings.yaml banner.natural_level)
        prompt = scene_natural_prompt(prompt, lvl, exact_extra=True)
        print(f"  (자연스러움 레벨 {lvl * 100:.0f}: {_level_name(lvl)})")
        print("  (장면: 손톱에 붙이지 않고 참고만 - " + (f"동그란 사진 {nat * 100:.0f}% : 원본 {r_orig * 100:.0f}%"
                                                  if gi and oi else "동그란 사진만" if gi else "원본 사진만") + ")")
        refined, usage, ms, kw = self._scene_call(prompt, [("scene.png", png_bytes(canvas), "image/png")] + images,
                                                  size, cw, ch, on_partial)
        if refined.size != (cw, ch):
            refined = refined.resize((cw, ch), Image.LANCZOS)
        out = self._with_inset(crop_to_ratio(refined), worn, guide, len(tips_all), keep)
        if self.a.settings["debug"]["save_images"]:
            save_debug("scene_" + tag, {"1_sent_scene": canvas, "3_refined": refined, "5_result": out,
                                        **({"2_ref_worn_example": worn} if gi else {}),
                                        **{f"0_tip{f}": tp for f, tp in zip(range(1, len(tips_all) + 1), tips_all)}},
                       text=json.dumps({"mode": "guide_and_original", "prompt": prompt, "fingers": tip_fingers,
                                        "analysis": analysis}, ensure_ascii=False, indent=1, default=str))
        info = self._scene_info(usage, kw, ms, tag, analysis, g_usd, {"length": "tip", "shape": "tip", "ratio": 0.0})
        print(f"  (장면 사진 · 팁 얹고 모델이 자연스럽게 다듬기 + 배경/음료) {scene_id} | 손가락 {tip_fingers} | {self.model} | "
              f"{kw['size']} | {ms / 1000:.1f}초 | {fmt_cost(info.get('usd'), info.get('krw'))}")
        return out, ms, info

    # ------------------------------------------------------------------ 장면: 손톱 위치를 모를 때 (이미지 모델이 손톱도 찾아요)
    @staticmethod
    def _nails_text(analysis, length_shape):
        n_len, n_shape = nail_length_shape(analysis, length_shape[0], length_shape[1])
        if length_shape[2]:      # 팁 세트 + 길이 · 모양 자동: 손톱마다 자기 팁 사진의 모양 · 길이 그대로
            return "tip", "tip", OWN_SHAPE_TIP_EN
        if n_len in ("keep", "unknown") and n_shape in ("unknown",):
            return n_len, n_shape, "Keep each nail's current length and shape."
        return n_len, n_shape, (
            f"Give every nail a {n_len.replace('_', ' ') if n_len not in ('keep', 'unknown') else 'natural'} "
            f"length and {n_shape if n_shape != 'unknown' else 'natural'} shape with a "
            f"{NAIL_TIP_EN.get(n_shape, 'natural')} free edge, and show the WHOLE design along the full nail "
            f"length; nails stay fully inside the picture.")

    def _plain_prompt(self, scene_id, side, an, tips, nails, desc):
        if tips:            # 세트: 손가락별 지시는 사진 크기를 정한 뒤에 넣어요 (자리표시자)
            nails += " {tip_fingers}"
        else:
            if an.get("has_nails"):
                nails += f" The nail design in image 2: {an['design_en']}" \
                    + (f" Accent nails: {an['accent_nails']}." if an.get("accent_nails") else "") \
                    + (f" Finish: {an['finish']}." if an.get("finish") else "")
            nails += finger_text(an, side)
        obj, drink_word = scene_object(self._scene_category(scene_id))
        drink, bg = _drink_and_bg(an, ("new nail colors", " whose colors and mood match the new nail design"))
        return SCENE_PROMPT.format(obj=obj, drink_word=drink_word, drink=drink.rstrip("."), bg=bg.rstrip("."),
                                   nails=nails) + _extra(desc)

    @staticmethod
    def _moved_hands(hands, W0, H0, W1, H1):
        """넓힌 만큼 손톱 위치도 옮겨요"""
        ox, oy = (W1 - W0) // 2, (H1 - H0) // 2
        mv = lambda x, y: ((x * W0 + ox) / W1, (y * H0 + oy) / H1)
        return [{"side": h["side"], "nails": {k: mv(x, y) for k, (x, y) in h["nails"].items()},
                 "geo": {k: geo_move(g, mv) for k, g in (h.get("geo") or {}).items()}} for h in hands]

    def _plain_images(self, design, canvas, tips, tip_fingers, fmap, side):
        """세트: 2번 이미지 = 손가락 배정표, 3번~ = 팁 하나씩, 마지막 = 손가락 지도. 세트가 아니면 2번 = 디자인 사진"""
        if tips:
            ref = tip_chart(tips, fingers=tip_fingers, mirror=(side == "left"))      # 왼손 = 새끼 ... 엄지
            ref.thumbnail((1536, 1536), Image.LANCZOS)
        else:
            ref = design.copy()
            ref.thumbnail((1024, 1024), Image.LANCZOS)
        images = [("scene.png", png_bytes(canvas), "image/png"),
                  ("finger_chart.png" if tips else "design.png", png_bytes(ref), "image/png")] \
            + [(f"tip{f}_{FINGER_KEYS[f - 1]}.png", png_bytes(tip_flat(t)), "image/png") for f, t in zip(tip_fingers, tips)] \
            + ([("finger_map.png", png_bytes(fmap), "image/png")] if fmap is not None else [])
        return ref, images

    def _scene_plain(self, scene, design, scene_id, tips, tip_fingers, hands, analysis, tips_all, desc, size, on_partial,
                     orig_set, length_shape):
        an = analysis or {}
        side = self.hand_side(scene_id)
        n_len, n_shape, nails = self._nails_text(analysis, length_shape)
        prompt = self._plain_prompt(scene_id, side, an, tips, nails, desc)
        cw, ch = self._scene_canvas()
        W0, H0 = scene.size
        scene, padded = pad_to_ratio(scene, cw, ch)
        prompt += PADDED_EN if padded else ""
        hands_c = self._moved_hands(hands, W0, H0, *scene.size) if hands else None
        canvas = scene.resize((cw, ch), Image.LANCZOS)
        fmap = finger_map(canvas, hands_c, set(tip_fingers)) if hands_c else None
        tag = os.path.splitext(os.path.basename(scene_id))[0]
        worn, guide, g_usd = self._worn_guide(tips_all, side, tag, analysis=analysis, design=orig_set)
        if tips:            # 세트: 팁 사진이 정답이에요. 틀릴 수 있는 전체 요약 글은 보내지 않아요
            prompt = prompt.replace("{tip_fingers}", finger_text(
                an, side, first_tip_image=3, tip_fingers=tip_fingers, ref_hands=hands_c,
                map_image=(3 + len(tips)) if fmap is not None else None, mirror=(side == "left")))
        ref, images = self._plain_images(design, canvas, tips, tip_fingers, fmap, side)
        out, usage, ms, kw = self._scene_call(prompt, images, size, cw, ch, on_partial)
        out = crop_to_ratio(out)
        if tips_all:
            out = self._with_inset(out, worn, guide, len(tips_all), [p for h in (hands_c or []) for p in h["nails"].values()])
        if self.a.settings["debug"]["save_images"]:
            save_debug("scene_" + tag, {"0_design_ref": ref, "1_sent_scene": canvas, "5_result": out,
                                        **({"1_finger_map": fmap} if fmap is not None else {}),
                                        **({"1_worn_reference": worn} if worn is not None else {}),
                                        **{f"0_tip{f}": t for f, t in zip(tip_fingers, tips)}},
                       text=json.dumps({"prompt": prompt, "analysis": analysis}, ensure_ascii=False, indent=1, default=str))
        info = self._scene_info(usage, kw, ms, tag, analysis, g_usd, {"length": n_len, "shape": n_shape, "ratio": 0.0})
        print(f"  (장면 사진) {scene_id} | {self.model} | {kw['size']} | {ms / 1000:.1f}초 | "
              f"{fmt_cost(info.get('usd'), info.get('krw'))}")
        return out, ms, info
