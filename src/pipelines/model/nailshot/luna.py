"""인식 모델(luna, Responses API) 호출: 디자인 인식 · 세트 찾기 · 세트 확인 · 팁 재확인 · 가격 읽기 · 뾰족한 팁 위치 보정.
OpenAIModel 이 이 기능을 물려받아요 (self.client · self.cost · self.a 를 씀)."""
import base64
import hashlib
import io
import json
import math
import threading
import time

import openai
from PIL import ImageDraw

from nailshot.config import REASONING, UserError
from nailshot.cost import fmt_cost
from nailshot.geometry import geo_redirect
from nailshot.images import b64_jpeg
from nailshot.prompt_text import POINTED_MAX_SHIFT, POINTED_MAX_TURN, POINTED_MIN_SHIFT, POINTED_MIN_TURN
from nailshot.prompts_luna import (ANALYSIS_INSTRUCTIONS, LUNA_PLACE_INSTRUCTIONS, LUNA_PLACE_SCHEMA,
                                   PRICE_INSTRUCTIONS, PRICE_SCHEMA, SCENE_ANALYSIS_SCHEMA, SCENE_CHOICE_INSTRUCTIONS,
                                   SET_INSPECT_INSTRUCTIONS, SET_INSPECT_SCHEMA, SPLIT_INSTRUCTIONS, SPLIT_MORE_TEXT,
                                   SPLIT_SCHEMA, TIP_ONE_BY_ONE_EN,
                                   TIP_VERIFY_INSTRUCTIONS, TIP_VERIFY_SCHEMA, TIPSET_INSTRUCTIONS)
from nailshot.sheet import SPLIT_MORE_ROUNDS, _price_font, cover_found_sets, new_sets_only
from nailshot.tip_chart import tip_chart

FINGER_NAMES = ["thumb", "index", "middle", "ring", "little"]
AUTH_ERROR = (500, "OpenAI API 키가 올바르지 않아요 (.env 확인)", "UPSTREAM_AUTH")


def _unit_pt(q):
    """[x, y] 가 0~1 사이 점인지"""
    return isinstance(q, list) and len(q) == 2 and all(0.0 <= float(v) <= 1.0 for v in q)


def _img_part(im, quality=90, detail="high"):
    return {"type": "input_image", "image_url": "data:image/jpeg;base64," + b64_jpeg(im, quality), "detail": detail}


def _place_annotated(im, geo, ks):
    """손가락마다 지금 손톱 자리(뿌리 점 + 방향 선)를 그린 사진 (luna 가 고칠 곳을 보게)"""
    W, H = im.size
    ann = im.copy()
    d = ImageDraw.Draw(ann)
    cols = [(255, 60, 60), (40, 200, 90), (60, 140, 255), (255, 170, 0), (200, 60, 255)]
    font = _price_font(max(14, W // 40))
    for k in ks:
        g = geo[k]
        b, tp = (g["base"][0] * W, g["base"][1] * H), (g["tip"][0] * W, g["tip"][1] * H)
        ex = (b[0] + (tp[0] - b[0]) * 1.6, b[1] + (tp[1] - b[1]) * 1.6)     # 긴 팁이 갈 방향까지
        c = cols[k - 1]
        d.line([b, ex], fill=c, width=max(2, W // 300))
        r = max(4, W // 160)
        d.ellipse((b[0] - r, b[1] - r, b[0] + r, b[1] + r), fill=c, outline="white")
        d.text((ex[0], ex[1]), "TIMRL"[k - 1], fill=c, font=font, anchor="mm", stroke_width=2, stroke_fill="white")
    return ann


def _place_fix(it, g, k, W, H):
    """luna 제안 1개 -> 고친 손톱 자리 또는 None (차이가 작거나 너무 크면 None)"""
    nb = (float(it["cuticle"][0]) * W, float(it["cuticle"][1]) * H)
    nd = (float(it["direction_point"][0]) * W - nb[0], float(it["direction_point"][1]) * H - nb[1])
    ob = (g["base"][0] * W, g["base"][1] * H)
    od = (g["tip"][0] * W - ob[0], g["tip"][1] * H - ob[1])
    if math.hypot(*nd) < 3 or math.hypot(*od) < 3:
        return None
    turn = abs((math.degrees(math.atan2(nd[1], nd[0]) - math.atan2(od[1], od[0])) + 180) % 360 - 180)
    wpx = max(4.0, float(g.get("w", 0.05)) * W)
    shift = math.hypot(nb[0] - ob[0], nb[1] - ob[1])
    th = k == 1                                  # 엄지는 더 많이 고쳐요
    mn_t, mn_s = (4, 0.15) if th else (POINTED_MIN_TURN, POINTED_MIN_SHIFT)
    mx_t, mx_s = (40, 0.6) if th else (POINTED_MAX_TURN, POINTED_MAX_SHIFT)
    msg = f"(회전 {turn:.0f}도, 이동 {shift / wpx:.2f}폭)"
    if turn < mn_t and shift < mn_s * wpx:
        print(f"  (뾰족한 팁 위치 보정) {it['finger']}: 차이가 작아 JSON 위치 그대로 {msg}")
        return None
    if turn > mx_t or shift > mx_s * wpx:
        print(f"  (뾰족한 팁 위치 보정) {it['finger']}: luna 제안이 너무 커서 무시 {msg}")
        return None
    print(f"  (뾰족한 팁 위치 보정) {it['finger']}: 회전 {turn:.0f}도, 큐티클 이동 {shift / wpx:.2f}폭")
    return geo_redirect(g, W, H, nb, nd)


def _verify_image(img, pts, bases, L):
    """세트 사진에 팁 번호표(빨간 동그라미)를 붙여요. 번호표는 팁 뿌리 너머(팁을 가리지 않게)"""
    W, H = img.size
    f = min(1.0, 1536 / max(W, H))
    im = img.convert("RGB").resize((max(1, round(W * f)), max(1, round(H * f))))
    d = ImageDraw.Draw(im)
    r = max(9, int(0.09 * L * f))
    font = _price_font(int(r * 1.4))
    for k, (x, y) in enumerate(pts):
        b = bases[k]
        if b:
            lx, ly = b[0] + (b[0] - x) * 0.35, b[1] + (b[1] - y) * 0.35
        else:
            lx, ly = x, y + 0.65 * L
        lx, ly = min(max(lx * f, r), im.width - r), min(max(ly * f, r), im.height - r)
        d.ellipse((lx - r, ly - r, lx + r, ly + r), fill=(220, 30, 60))
        d.text((lx, ly), str(k + 1), fill="white", font=font, anchor="mm")
    return im


def _scene_choice(pool):
    """장면 사진 후보 설명 -> instructions 에 붙일 글"""
    cats = "; ".join(dict.fromkeys(
        f"{s['category']} ({s['keywords']})" if s["keywords"] else s["category"] for s in pool))
    labels = ", ".join(f"{i + 1}=[{s['category']}] {s['title']}" for i, s in enumerate(pool))
    return SCENE_CHOICE_INSTRUCTIONS.format(n=len(pool), cats=cats, labels=labels)


def _tip_chart_part(tip_images):
    """팁 하나씩 (둘레 하얗게) 사진 한 장 -> content 2개. 실패하면 []"""
    try:
        ch = tip_chart(tip_images, korean=False, height=320)
        ch.thumbnail((2048, 2048))
        cb = io.BytesIO()
        ch.save(cb, "JPEG", quality=90)
    except Exception as e:
        print(f"  ! 팁 하나씩 사진을 만들지 못했어요 (세트 사진만 보내요): {type(e).__name__}: {e}")
        return []
    return [{"type": "input_text", "text": "Final image: the same tips of the sharp row, cut out one "
             "by one in left-to-right order (1 = leftmost ... 5 = rightmost)."},
            {"type": "input_image", "image_url": "data:image/jpeg;base64,"
             + base64.b64encode(cb.getvalue()).decode(), "detail": "high"}]


class LunaMixin:
    def _responses(self, kw, model, effort):
        """인식 모델(Responses API) 호출. effort 를 이 모델이 안 받으면 그 값만 기억해 두고 빼고 다시 보내요."""
        if effort and (model, effort) not in self.bad_efforts:
            kw["reasoning"] = {"effort": effort}
        try:
            return self.client.responses.create(**kw)
        except openai.BadRequestError as e:
            if "reasoning" in kw and "reason" in (getattr(e, "message", "") or str(e)).lower():
                kw.pop("reasoning")
                self.bad_efforts.add((model, effort))
                print(f"  ! {model} 는 reasoning_effort={effort} 를 받지 않아서 빼고 다시 보내요")
                return self.client.responses.create(**kw)
            raise

    def _record_text_cost(self, r, model, t0, label):
        try:
            cost = self.cost.text_cost(getattr(r, "usage", None), model)
            cost["seconds"] = round(time.time() - t0, 1)
            self.cost.record_analysis_only(cost, label, label=label)
        except Exception:
            pass

    def _luna_json(self, name, instructions, schema, content, effort="low", max_tokens=4000, label=""):
        """luna 호출 1번 -> JSON dict. 실패하면 예외 그대로. 비용은 기록해요."""
        model = self.a.settings["design_analysis"]["model"]
        kw = dict(model=model, instructions=instructions, max_output_tokens=max_tokens,
                  input=[{"role": "user", "content": content}],
                  text={"format": {"type": "json_schema", "name": name, "schema": schema, "strict": True}})
        t0 = time.time()
        r = self._responses(kw, model, effort)
        data = json.loads(r.output_text)
        self._record_text_cost(r, model, t0, label)
        return data

    def read_prices(self, text):
        """추가 요청 글 -> luna 가 읽은 (가격 라벨 ['6.5', '7.0', ...] (만원 단위), 가격을 뺀 나머지 글).
        숫자 해석은 모두 luna 가 해요 (PRICE_INSTRUCTIONS 규칙). 실패하면 ([], 원래 글)."""
        text = str(text or "").strip()
        if not text:
            return [], "", [], 0
        try:
            data = self._luna_json("prices", PRICE_INSTRUCTIONS, PRICE_SCHEMA,
                                   [{"type": "input_text", "text": text}], max_tokens=2000, label="(가격 읽기)")
        except Exception as e:
            print(f"  ! 가격 읽기 실패 -> 가격표 없이 진행: {type(e).__name__}: {str(e)[:200]}")
            return [], text, [], 0
        labels = [str(x).strip() for x in data.get("prices") or [] if str(x).strip()]
        rules = [x for x in data.get("rules") or [] if isinstance(x, dict)]
        try:
            expected_sets = max(0, min(30, int(data.get("expected_sets") or 0)))
        except (TypeError, ValueError):
            expected_sets = 0
        return labels, str(data.get("rest") or "").strip(), rules, expected_sets

    def luna_place(self, img, geo, fingers, tag=""):
        """뾰족한 팁: luna 가 손가락마다 큐티클 · 손가락 방향을 다시 봐서 손톱 자리를 고쳐요 -> (새 geo, 고친 손가락 수)."""
        ks = [k for k in fingers if k in geo]
        if not ks:
            return geo, 0
        im = img.convert("RGB").copy()
        f = min(1.0, 1280 / max(im.size))
        im = im.resize((max(1, round(im.width * f)), max(1, round(im.height * f))))
        W, H = im.size
        label = "(뾰족한 팁 위치 보정)"
        try:
            data = self._luna_json("grade", LUNA_PLACE_INSTRUCTIONS, LUNA_PLACE_SCHEMA, [
                {"type": "input_text", "text": "Fingers to check: " + ", ".join(FINGER_NAMES[k - 1] for k in ks) + "."},
                _img_part(im), _img_part(_place_annotated(im, geo, ks))], effort="medium", label=label)
        except Exception as e:
            print(f"  ! 자동 평가 실패 ({label}): {type(e).__name__}: {str(e)[:150]}")
            return geo, 0
        out, fixed = dict(geo), 0
        for it in data.get("fingers") or []:
            if it.get("finger") not in FINGER_NAMES:
                continue
            k = FINGER_NAMES.index(it["finger"]) + 1
            if k not in out or not it.get("needs_fix") or not (_unit_pt(it.get("cuticle"))
                                                                and _unit_pt(it.get("direction_point"))):
                continue
            g = _place_fix(it, out[k], k, W, H)
            if g:
                out[k] = g
                fixed += 1
        return out, fixed

    def verify_tips(self, img, pts, ends, bases, L, doubt, crops):
        """세트 사진 + 점수가 낮은 팁들(doubt, 0부터) + 그 잘린 결과 -> luna 가 본 팁 위치 {k: {"pt", "end", "base"}}
        (세트 사진 픽셀). 실패하면 예외."""
        W, H = img.size
        nums = [k + 1 for k in doubt]
        content = [{"type": "input_text", "text": (
            f"Image 1 = the tip set with red number labels. Check tips {nums}. The next images are the automatic crops "
            "of those tips in the same order: " + ", ".join(f"image {i + 2} = crop of tip {n}" for i, n in enumerate(nums))
            + ".")}, _img_part(_verify_image(img, pts, bases, L))]
        for c in crops:
            cc = c.convert("RGB")
            cc.thumbnail((384, 384))
            content.append(_img_part(cc, 88))
        t0 = time.time()
        data = self._luna_json("tip_check", TIP_VERIFY_INSTRUCTIONS, TIP_VERIFY_SCHEMA, content, label="(팁 다시 확인)")
        out = {}
        for it in data.get("tips") or []:
            k = int(it.get("number", 0)) - 1
            c, e, b = it.get("center"), it.get("free_edge"), it.get("base")
            if k not in doubt or not (_unit_pt(c) and _unit_pt(e) and _unit_pt(b)):
                continue                           # crop_ok 라고 해도 위치로 다시 잘라 보고 점수로 골라요
            out[k] = {"pt": (float(c[0]) * W, float(c[1]) * H), "end": (float(e[0]) * W, float(e[1]) * H),
                      "base": (float(b[0]) * W, float(b[1]) * H)}
            print(f"  [팁 다시 확인] {k + 1}번 팁: " + ("luna: 괜찮음" if it.get("crop_ok") else it.get("problem_ko", "")))
        print(f"  (luna 팁 다시 확인: 팁 {nums} -> 고칠 팁 {[k + 1 for k in out]}, {time.time() - t0:.1f}초)")
        return out

    def inspect_set(self, img):
        """세로로 세워 자른 세트 사진 1장 -> luna 가 본 {free_edge_at_top, shape, length, tips[{x, top, bottom, w}],
        reference, note_ko} (좌표는 이 사진 기준 0~1). 실패하면 예외."""
        im = img.convert("RGB").copy()
        im.thumbnail((1024, 1024))
        return self._luna_json("set_inspect", SET_INSPECT_INSTRUCTIONS, SET_INSPECT_SCHEMA,
                               [{"type": "input_text", "text": "Inspect this nail tip set."}, _img_part(im)],
                               label="(세트 확인)")

    def split_sheet(self, img, effort=None, expected_sets=0):
        """⓪ 팁 모음 사진 1장 -> 세트 목록 [{tips:[{x,y}], tip_length, complete, summary_ko}], 비용 dict.
        세트 사진이 아니면 빈 목록."""
        sh = self.a.settings["sheet"]
        effort = effort if effort in REASONING else sh["reasoning_effort"]
        sets, cost = self._split_once(img, effort, expected_sets=expected_sets)
        rounds = 0
        while sets and rounds < SPLIT_MORE_ROUNDS:      # 찾은 세트를 하얗게 가리고 남은 세트를 더 찾아요
            remaining = max(0, expected_sets - len(sets)) if expected_sets else 0
            if expected_sets and remaining == 0:
                break
            rounds += 1
            more, c2 = self._split_once(cover_found_sets(img, sets), effort, SPLIT_MORE_TEXT, quiet=True,
                                        expected_sets=remaining)
            if c2.get("usd") is not None and cost.get("usd") is not None:
                cost["usd"] += c2["usd"]
            cost["seconds"] = round(cost.get("seconds", 0) + c2.get("seconds", 0), 1)
            add = new_sets_only(sets, more)
            print(f"  세트 더 찾기 {rounds}번째 (찾은 세트 가리고): 새 세트 {len(add)}개")
            if not add:
                break
            sets = sets + add
        if rounds:
            print(f"  -> 세트 모두 {len(sets)}개")
        if expected_sets and len(sets) != expected_sets:
            raise UserError(422, f"세트를 {len(sets)}개로 인식했지만 프롬프트에 적은 세트 수는 {expected_sets}개예요. "
                            "세트를 잘못 배정하지 않도록 생성을 멈췄습니다. 사진과 세트 수를 확인해 다시 시도해 주세요.",
                            "INVALID_REQUEST")
        return sets, cost

    def _split_once(self, img, effort=None, text="Find the nail tip sets.", quiet=False, expected_sets=0):
        model = self.a.settings["design_analysis"]["model"]
        effort = effort if effort in REASONING else self.a.settings["sheet"]["reasoning_effort"]
        im = img.copy()
        im.thumbnail((1536, 1536))
        instruction = (f"{text} Return exactly {expected_sets} complete sets." if expected_sets else text)
        kw = dict(model=model, instructions=SPLIT_INSTRUCTIONS, max_output_tokens=16000,
                  input=[{"role": "user", "content": [{"type": "input_text", "text": instruction}, _img_part(im)]}],
                  text={"format": {"type": "json_schema", "name": "tip_sets", "schema": SPLIT_SCHEMA, "strict": True}})
        t0 = time.time()
        try:
            r = self._responses(kw, model, effort)
            data = json.loads(r.output_text)
        except openai.AuthenticationError:
            raise UserError(*AUTH_ERROR)
        except openai.RateLimitError as e:
            raise UserError(429, "OpenAI 사용량/요금 한도에 걸렸어요. 잠시 후 다시 시도하세요.", "RATE_LIMITED") from e
        except Exception as e:
            print("  ! 세트 나누기 실패" + ("" if quiet else " -> 사진 전체를 1개로") + f": {type(e).__name__}: {str(e)[:200]}")
            return [], {"usd": 0.0}
        cost = self.cost.text_cost(getattr(r, "usage", None), model)
        cost["seconds"] = round(time.time() - t0, 1)
        self.cost.record_analysis_only(cost, "(세트 나누기)", label="(세트 나누기)")
        sets = data.get("sets") or [] if data.get("is_tip_sheet") else []
        print(f"  세트 나누기 ({model}, effort {effort or '기본'}): {len(sets)}세트"
              f" (온전한 {sum(1 for x in sets if x.get('complete'))})  {cost['seconds']}초"
              f"  {fmt_cost(cost['usd'], self.cost.krw_of(cost['usd']))}")
        return sets, cost

    # ------------------------------------------------------------------ 디자인 인식 + 장면 사진 고르기
    def analyze_design(self, raw_bytes, design, effort=None, tipset=False, tip_images=None):
        """-> (생성에 쓸 디자인 참고 이미지, 인식 결과 dict 또는 None). 같은 사진은 다시 돈 내지 않게 기억해요.
        nailhand 장면 사진 중에서 고르고 음료 색 · 배경도 정해요.
        tip_images: 팁 세트일 때 팁을 하나씩 자른 사진(왼쪽부터, 둘레는 하얗게) -> luna 에 1~5번으로 함께 보여줘요
        effort: 이번 요청의 Reasoning effort (None/"" = settings.yaml design_analysis.reasoning_effort)"""
        cfg = self.a.settings["design_analysis"]
        effort = effort if effort in REASONING else cfg["reasoning_effort"]
        # 같은 사진이라도 effort / 팁 세트 여부가 다르면 다시 인식해요
        key = hashlib.sha256(raw_bytes).hexdigest() + ":" + (effort or "default") + ":scene" + (":tips2" if tipset else "")
        # 같은 사진을 동시에 두 번 분석하지 않게
        with self.analysis_lock:
            ev = self.analysis_pending.get(key)
            mine = ev is None and key not in self.analysis_cache
            if mine:
                self.analysis_pending[key] = threading.Event()
        if ev is not None:
            ev.wait(timeout=120)
        try:
            if key in self.analysis_cache:
                an = dict(self.analysis_cache[key], cached_result=True)
            elif not mine:
                return design, None        # 앞선 분석이 실패했어요 -> 사진 그대로
            else:
                an = self._new_analysis(key, design, effort, tipset, tip_images)
                if an is None:
                    return design, None
            self._print_analysis(an)
            return design, an
        finally:
            if mine:
                with self.analysis_lock:
                    self.analysis_pending.pop(key).set()

    def _analysis_request(self, design, tipset, tip_images):
        """-> (instructions, content)"""
        buf = io.BytesIO()
        design.save(buf, "JPEG", quality=90)
        content = [{"type": "input_text", "text": "Analyze the nail design in this photo."},
                   {"type": "input_image", "image_url": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode(),
                    "detail": "high"}]
        instructions = ANALYSIS_INSTRUCTIONS + (TIPSET_INSTRUCTIONS if tipset else "")
        if self.scene_url:          # 장면 사진 중에서 고르고 음료 색 · 배경까지 (같은 호출)
            instructions += _scene_choice(self.scene_hands)
            content += [{"type": "input_text", "text": f"Image 2: the {len(self.scene_hands)} candidate scene photos."},
                        {"type": "input_image", "image_url": self.scene_url, "detail": "high"}]
        else:
            instructions += (" Set hand_index=0 and hand_reason_ko=''. Still fill scene_drink_en, "
                             "scene_background_en and scene_ko for a drink photo matching this design.")
        if tipset and tip_images:     # 팁을 하나씩 (둘레 하얗게) -> 손가락별로 나눠 인식이 잘되게
            part = _tip_chart_part(tip_images)
            if part:
                content += part
                instructions += TIP_ONE_BY_ONE_EN
        return instructions, content

    def _new_analysis(self, key, design, effort, tipset, tip_images):
        """인식 모델 호출 -> 인식 결과 dict. 실패하면 None (사진을 그대로 참고 이미지로 써요)."""
        model = self.a.settings["design_analysis"]["model"]
        instructions, content = self._analysis_request(design, tipset, tip_images)
        kw = dict(model=model, instructions=instructions, max_output_tokens=4000,
                  input=[{"role": "user", "content": content}],
                  text={"format": {"type": "json_schema", "name": "nail_design", "schema": SCENE_ANALYSIS_SCHEMA,
                                   "strict": True}})
        t0 = time.time()
        try:
            r = self._responses(kw, model, effort)
            data = json.loads(r.output_text)
        except openai.AuthenticationError:
            raise UserError(*AUTH_ERROR)
        except Exception as e:
            print(f"  ! 디자인 인식 실패 -> 사진을 그대로 써요: {type(e).__name__}: {str(e)[:200]}")
            return None
        an = {**data, **self.cost.text_cost(getattr(r, "usage", None), model),
              "seconds": round(time.time() - t0, 1), "key": key, "unbilled": True, "tipset": bool(tipset),
              "reasoning_effort": effort or ""}
        hi, pool = int(data.get("hand_index") or 0), self.scene_hands
        an["suggested_hand"] = pool[hi - 1]["id"] if 1 <= hi <= len(pool) else None
        self.cost.record_analysis_only(an, "(디자인 인식)")      # 비용은 인식한 순간 기록
        self.analysis_cache[key] = an
        if len(self.analysis_cache) > 200:
            self.analysis_cache.pop(next(iter(self.analysis_cache)))
        return an

    def _print_analysis(self, an):
        print(f"  디자인 인식 ({an['model']}{', 이전 결과 재사용' if an.get('cached_result') else ''}): "
              f"{an['summary_ko']}  [확신도 {an['confidence']:.2f}]"
              + (f"  -> 추천 손: {an['suggested_hand']} ({an.get('hand_reason_ko', '')})" if an.get("suggested_hand") else "")
              + (f"\n    음료 · 배경: {an['scene_ko']}" if an.get("scene_ko") else ""))
        if not an.get("cached_result"):
            print(f"    인식 토큰: 입력 {an['input']:,} / 출력 {an['output']:,} (추론 {an['reasoning']:,})"
                  f"  비용 {fmt_cost(an['usd'], self.cost.krw_of(an['usd']))}  {an['seconds']}초")
        if not an["has_nails"]:
            raise UserError(422, "사진에서 네일 디자인을 찾지 못했어요. 손톱이 잘 보이는 사진을 올려 주세요. "
                                 f"({an['summary_ko']})", "NO_NAILS_DETECTED")
