"""동그란 사진 생성 (GuideMixin)."""
import base64
import io
import os

from nailshot.config import FINGER_KEYS, FINGER_LABELS_KO, FINGERS, TIP_BG_COLOR, _RetryFixedSize, save_debug
from nailshot.cost import fmt_cost
from nailshot.geometry import geo_move, orient_text, side_view_text
from nailshot.images import canvas_size, pad_to_ratio, png_bytes
from nailshot.paste import TIP_KEEP_LENGTH, _nail_box, add_guide_inset, guide_paste, tip_flat
from nailshot.prompt_text import (
    POINTED_LEN_RANGE,
    character_dir_text,
    zone_text,
    guide_natural_level,
    guide_finger_ratios,
    is_pointed,
    original_set_image,
    original_set_text,
    ornament_3d_text,
    ornament_guide_source_text,
    ornament_text,
    pointed_text,
    raised_fingers,
    ornament_original_text,
    rough_soft,
    thumb_soft,
    tip_ornaments,
    tip_shape_text,
)
from nailshot.prompts_image import (
    GUIDE_NATURAL_EN,
    GUIDE_ORNAMENT_SOLID_EN,
    GUIDE_STRICT_EN,
    NAIL_ART_KEEP_EN,
    OUTLINE_FOLLOW_EN,
    OUTLINE_KEEP_LEN_EN,
    SCENE_NATURAL_MID_EN,
    TIP_LENGTH_EN,
    WORN_GUIDE_PROMPT,
)
from nailshot.report import run_note
from nailshot.scene_guide import PRETURN_ORIG_EN, SCENE_PRETURN, scene_dirs, turn_deg, turn_image


LOCK_DIRECTION_EN = (
    " DIRECTION LOCK: in image 1 every tip, the thumb included, is already laid at full strength in its correct "
    "direction. Keep each motif exactly where it is along its nail: whatever lies toward the fingertip end in image 1 "
    "stays at the fingertip end, whatever lies toward the cuticle stays at the cuticle (flower heads, stems, leaves, "
    "petals, charms and patterns included). Never stand a motif upright for the viewer, never flip it end to end, "
    "never mirror it - even if a flower then grows sideways or downward. Only refine edges, curvature, light and "
    "gloss.")


class GuideMixin:
    """동그란 사진: 참조용 손(reference)에 팁을 씌워요"""

    def _with_inset(self, out, worn, guide, n_tips, avoid):
        """결과 사진 아래 빈 곳에 팁을 씌운 참조용 손(worn)을 동그랗게 넣어요."""
        if worn is None or not guide or not self.a.settings["banner"].get("guide_inset", True):
            return out
        try:
            sq = _nail_box(worn, guide["geo"], list(range(1, n_tips + 1)), 0.18, square=True)
            print(f"  (동그란 참조 사진 넣음: {os.path.basename(guide['path'])})")
            return add_guide_inset(out, sq, avoid)
        except Exception as e:
            print(f"  ! 동그란 참조 사진을 넣지 못했어요: {type(e).__name__}: {e}")
            return out

    def _lock_dir(self):
        """settings.yaml banner.guide_lock_direction (기본 true): 동그란 사진 네일 그림 방향 고정"""
        return bool(self.a.settings["banner"].get("guide_lock_direction", True))

    def _pick_guide(self, side):
        return getattr(self, "guides", {}).get("left" if side == "left" else "right")

    def _guide_canvas(self, start):
        """붙인 그림 -> 모델에 보낼 캔버스 (cw, ch, 넓힌 그림, ox, oy)"""
        W0, H0 = start.size
        if self.flex_size():
            cw = 1024
            ch = max(256, round(cw * H0 / W0 / 16) * 16)
        else:
            cw, ch = canvas_size(W0, H0)
        img, _ = pad_to_ratio(start, cw, ch)
        return cw, ch, img, (img.width - W0) // 2, (img.height - H0) // 2

    def _guide_tier(self, first):
        g_lvl = guide_natural_level(self.a.settings)     # settings.yaml banner.guide_natural_level
        g_tier = 0 if g_lvl < 0.34 else 1 if g_lvl < 0.67 else 2
        if first:
            print(f"  (동그란 사진 자연스러움 레벨 {g_lvl * 100:.0f}: "
                  + ("정확히 복사" if g_tier == 0 else "균형" if g_tier == 1 else "자연스러움 최우선") + ")")
        return g_tier

    def _guide_prompt(self, side, fingers, geo_p, cw, ch, g_tier, analysis, tips, design):
        """동그란 사진 프롬프트 -> (프롬프트, 손가락별 미리 돌릴 방향, 원본 세트 사진 또는 None)"""
        names = ", ".join(f"image {i + 2} = tip {k} ({FINGERS[k - 1]})" for i, k in enumerate(fingers))
        prompt = WORN_GUIDE_PROMPT.format(side="left" if side == "left" else "right", names=names)
        if g_tier >= 1:                # 균형 이상: '디자인 절대 바꾸지 마' 문장을 빼요
            for s in GUIDE_STRICT_EN:
                prompt = prompt.replace(s, "")
        tip_names = {k: f"image {i + 2}" for i, k in enumerate(fingers)}
        gdirs = scene_dirs([geo_p], fingers, cw, ch) if SCENE_PRETURN else {}
        prompt += (orient_text([geo_p], fingers, cw, ch, tip_names, preturned=bool(gdirs))
                   + ("" if g_tier == 2 else NAIL_ART_KEEP_EN))
        if TIP_KEEP_LENGTH:
            prompt = prompt.replace(OUTLINE_FOLLOW_EN, OUTLINE_KEEP_LEN_EN) + TIP_LENGTH_EN
        prompt += side_view_text([geo_p], fingers, tip_names)
        prompt += tip_shape_text(analysis, tips) + pointed_text(analysis, fingers)
        text, orig = self._guide_original(analysis, fingers, design, gdirs)
        orig_ref = f"image {len(fingers) + 2}" if orig else None
        prompt += text + {2: GUIDE_NATURAL_EN, 1: SCENE_NATURAL_MID_EN}.get(g_tier, "")
        prompt += ornament_text(analysis, fingers, tip_names, orig_ref=orig_ref)
        prompt += self._solid_ornament_text(analysis, fingers)
        prompt += ornament_3d_text(analysis, fingers, solid=False)   # '정확히 복사' 예외: 장식은 모양만 정확히, 입체감은 다시
        return prompt + character_dir_text(analysis, fingers) + zone_text(analysis, fingers), gdirs, orig

    def _guide_original(self, analysis, fingers, design, gdirs):
        """동그란 사진에 보낼 원본 세트 사진 + 그 소개 문장 -> (문장, 원본 사진 또는 None). 원본은 맨 마지막 이미지.
        - 보통: 원본 비율 (guide_original_ratio) + 장식 손가락만 더 높은 비율 (guide_ornament_original_ratio)
        - 방향 고정(guide_lock_direction): 원본 비율은 안 써요 (팁이 위로 선 원본대로 세워 다시 그리면 무늬가 뒤집혀요).
          단, 입체 장식이 있는 손가락이 있으면 원본을 '장식 모양 전용'으로 보내요 (banner.guide_ornament_original)
          -> 장식 모양만 [팁 사진 + 원본], 방향 · 위치 · 나머지 디자인은 진하게 붙인 팁 그대로 (장면의 D 와 같은 규칙)"""
        n_img = len(fingers) + 2
        if self._lock_dir():
            hit = raised_fingers(analysis, fingers) if self.a.settings["banner"].get("guide_ornament_original", True) else []
            orig = original_set_image(design, 1.0) if hit else None
            if orig:
                print(f"  (동그란 사진: 입체 장식 손가락 {[FINGERS[k - 1] for k in hit]} - 원본 세트 사진을 장식 모양 전용으로 보냄"
                      f" = 이미지{n_img})")
            return LOCK_DIRECTION_EN + (ornament_guide_source_text(analysis, fingers, n_img) if orig else ""), orig
        ratio, boost = guide_finger_ratios(self.a.settings, analysis, fingers)
        orig = original_set_image(design, max([ratio, *boost.values()]))   # 올린 팁 세트 원본 -> 원본을 보고 다듬어 그려요
        if not orig:
            return "", None
        # 손 전체 비율이 0 이어도 장식 손가락 때문에 원본을 보내면 가장 약한 구간 문장으로 소개해요
        return (original_set_text(n_img, ratio if ratio > 0 else 0.01) + (PRETURN_ORIG_EN if gdirs else "")
                + ornament_original_text(boost, ratio, f"image {n_img}")), orig

    @staticmethod
    def _solid_ornament_text(analysis, fingers):
        """입체 장식이 있는 손가락 -> 장식을 불투명하게 그리라는 문장 (없으면 '')"""
        hit = sorted(k for k, items in tip_ornaments(analysis, fingers).items() if any(r for _, r, _ in items))
        if not hit:
            return ""
        names = [FINGERS[k - 1] for k in hit]
        who = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
        return GUIDE_ORNAMENT_SOLID_EN.format(fingers=f"The {who} nail" + ("s" if len(names) > 1 else ""))

    @staticmethod
    def _guide_tip_files(fingers, tips, gdirs):
        """참조 손 손톱 방향대로 미리 돌린 팁 사진들"""
        return [(f"tip{k}_{FINGER_KEYS[k - 1]}.png",
                 png_bytes(turn_image(tip_flat(t), turn_deg(*gdirs[k]), fill=TIP_BG_COLOR) if k in gdirs
                           else tip_flat(t)), "image/png")
                for k, t in zip(fingers, tips)]

    def _guide_request(self, start, guide, tips, fingers, side, analysis, design, attempt):
        """동그란 사진 그리기 요청 -> (kw, 넓힌 그림, ox, oy, 품질, 프롬프트)"""
        from PIL import Image
        W0, H0 = start.size
        cw, ch, img, ox, oy = self._guide_canvas(start)
        geo_p = {k: geo_move(g, lambda x, y: ((x * W0 + ox) / img.width, (y * H0 + oy) / img.height))
                 for k, g in guide["geo"].items()}
        g_tier = self._guide_tier(attempt == 0)
        prompt, gdirs, orig = self._guide_prompt(side, fingers, geo_p, cw, ch, g_tier, analysis, tips, design)
        q = str(self.a.settings["banner"].get("guide_quality") or "low")     # 동그란 사진 = 빠르게(저렴한 품질)
        kw = dict(model=self.model, prompt=prompt, n=1, size=f"{cw}x{ch}", quality=q,
                  image=[("hand.png", png_bytes(img.resize((cw, ch), Image.LANCZOS)), "image/png")]
                  + self._guide_tip_files(fingers, tips, gdirs) + ([orig] if orig else []))
        if gdirs and attempt == 0:
            print("  (동그란 사진: 손가락별 팁 사진을 참조 손 손톱 방향대로 미리 돌려 보냄)")
        self._image_options(kw, False)
        return kw, img, ox, oy, q, prompt

    def _worn_start(self, guide, tips, fingers, pointed, design, use_model, analysis=None):
        """팁을 손톱 자리에 그대로 붙인 그림 (start) + 모델이 실패했을 때 쓸 그림을 만드는 함수 (hard)"""
        lr = POINTED_LEN_RANGE if pointed else None
        soft = None
        if use_model and self._lock_dir():
            print("  (동그란 사진: 방향 고정 - 팁을 진하게 붙여요. 원본 세트 사진은 입체 장식 모양 전용으로만)")
        elif use_model:
            ratio, boost = guide_finger_ratios(self.a.settings, analysis, fingers)
            soft = rough_soft(fingers, ratio, boost) if design is not None else thumb_soft(fingers)
            if boost:
                print("  (동그란 사진: 장식 손가락 " + ", ".join(FINGER_LABELS_KO[k - 1] for k in sorted(boost))
                      + f" 은 원본 비율 {round(max(boost.values()) * 100)}% 로 그려요)")
        start = guide_paste(guide, tips, fingers, len_range=lr, geo=guide["geo"], soft=soft)
        # 모델이 실패해서 붙인 그림을 그대로 쓸 때는 엄지도 진하게 다시 붙여요
        hard = lambda: guide_paste(guide, tips, fingers, len_range=lr, geo=guide["geo"]) \
            if (thumb_soft(fingers) or design is not None) and use_model else start
        return start, hard

    def _worn_guide(self, tips, side, tag="", analysis=None, design=None):
        """참조용 손(왼손 레퍼런스 -> guide_left, 오른손 -> guide_right)에 팁을 엄지~새끼 순서 · 방향대로 씌워요.
        팁을 먼저 손톱 자리에 그대로 붙인 그림을 Image-2 가 저렴한 품질(low)로 자연스럽게 다듬어요 (디자인은 그대로).
        -> (씌운 사진, guide, 요금 usd). 참조용 손이 없으면 (None, None, 0). 모델이 실패하면 붙인 그림 그대로 (요금 0)."""
        from PIL import Image
        guide = self._pick_guide(side)
        if not guide or not tips:
            return None, None, 0.0
        run_note(**{"동그란 사진 레퍼런스": os.path.basename(guide["path"])})
        fingers = list(range(1, len(tips) + 1))
        ggeo = guide["geo"]
        pointed = is_pointed(analysis)
        guide = dict(guide, geo=ggeo)      # 실제로 팁을 붙인 자리 (장면으로 옮길 때 이 자리에서 잘라요)
        use_model = bool(self.a.settings["banner"].get("guide_model", True))
        start, hard = self._worn_start(guide, tips, fingers, pointed, design, use_model, analysis)
        if not use_model:
            return start, guide, 0.0
        W0, H0 = start.size
        for attempt in (0, 1):
            kw, img, ox, oy, q, prompt = self._guide_request(start, guide, tips, fingers, side, analysis, design, attempt)
            try:
                b64, usage, ms = self._image_call(kw)
            except _RetryFixedSize:
                self.no_flex_size = True
                continue
            except Exception as e:
                print(f"  ! 참조용 손에 팁 씌우기 실패 - 붙인 그림을 그대로 써요: {type(e).__name__}: {e}")
                return hard(), guide, 0.0
            out = Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB").resize(img.size, Image.LANCZOS)
            out = out.crop((ox, oy, ox + W0, oy + H0))
            info = self.cost.record(usage, self.model, q, kw.get("complexity"), kw["size"], ms / 1000, "guide:" + tag)
            usd = float(info.get("usd") or 0.0)
            print(f"  (참조용 손에 팁 씌움) {os.path.basename(guide['path'])} | {self.model} {q} | {kw['size']} | "
                  f"{ms / 1000:.1f}초 | {fmt_cost(info.get('usd'), info.get('krw'))}")
            if self.a.settings["debug"]["save_images"]:
                save_debug("guide_" + (tag or "hand"), {"0_paste_start": start, "5_worn": out}, text=prompt)
            return out, guide, usd
        return hard(), guide, 0.0
