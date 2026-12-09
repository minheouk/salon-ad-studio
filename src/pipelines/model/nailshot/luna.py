"""인식 모델 호출 (LunaMixin)."""
import base64
import io
import json
import threading
import time

from nailshot.config import REASONING, UserError
from nailshot.cost import fmt_cost
from nailshot.images import b64_jpeg
from nailshot.nail_ref import (
    _NAIL_REF_LENGTHS,
    NAIL_REF_ONLY,
    NAIL_REF_USE,
    load_nail_refs,
    nail_ref_label,
    nail_ref_sheet,
    snap_nail_ref,
)
from nailshot.prompts_image import THUMB_SCENE_EN
from nailshot.prompts_luna import (
    ANALYSIS_INSTRUCTIONS,
    PRICE_INSTRUCTIONS,
    PRICE_SCHEMA,
    SCENE_ANALYSIS_SCHEMA,
    SCENE_CHOICE_INSTRUCTIONS,
    SET_INSPECT_INSTRUCTIONS,
    SET_INSPECT_SCHEMA,
    SPLIT_INSTRUCTIONS,
    SPLIT_MORE_TEXT,
    SPLIT_SCHEMA,
    TIP_MEASURE_INSTRUCTIONS,
    TIP_MEASURE_SCHEMA,
    TIP_ONE_BY_ONE_EN,
    TIP_VERIFY_INSTRUCTIONS,
    TIP_VERIFY_SCHEMA,
    TIPSET_INSTRUCTIONS,
)
from nailshot.sheet import (
    SPLIT_MORE_ROUNDS,
    _price_font,
    cover_found_sets,
    drop_duplicate_sets,
    new_sets_only,
    regroup_sets_by_gaps,
)
from nailshot.tip_chart import tip_chart


class LunaMixin:
    """인식 모델(luna): 디자인 인식 · 세트 나누기 · 세트 확인 · 팁 위치 다시 확인 · 뾰족한 팁 자리 고치기"""

    # ------------------------------------------------------------------------------------------
    # 1단계: 업로드한 사진에서 네일 디자인 인식 (Responses API + 비전 모델)
    # ------------------------------------------------------------------------------------------
    def _responses(self, kw, model, effort):
        """인식 모델(Responses API) 호출. effort 를 이 모델이 안 받으면 그 값만 기억해 두고 빼고 다시 보내요."""
        import openai
        if effort and (model, effort) not in self.bad_efforts:
            kw["reasoning"] = {"effort": effort}
        try:
            return self.client.responses.create(**kw)
        except openai.BadRequestError as e:
            if "reasoning" in kw and "reason" in (getattr(e, "message", "") or str(e)).lower():
                kw.pop("reasoning"); self.bad_efforts.add((model, effort))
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
        """추가 요청 글 -> luna 가 읽은 (가격 라벨 ['6.5', '7.0', ...] (만원 단위), 가격을 뺀 나머지 글,
        위치별 가격 규칙 [{selector, number, price}], 적은 총 세트 수 (없으면 0)).
        숫자 해석은 모두 luna 가 해요 (PRICE_INSTRUCTIONS 규칙). 실패하면 ([], 원래 글, [], 0)."""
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

    def _judge(self, label, instructions, schema, content, effort="low"):
        """평가용 luna 호출 1번 -> dict (실패하면 None). 비용 · 시간은 보고서 '평가' 단계로 기록."""
        da = self.a.settings["design_analysis"]
        kw = dict(model=da["model"], instructions=instructions, max_output_tokens=4000,
                  input=[{"role": "user", "content": content}],
                  text={"format": {"type": "json_schema", "name": "grade", "schema": schema, "strict": True}})
        t0 = time.time()
        try:
            r = self._responses(kw, da["model"], effort)
            data = json.loads(r.output_text)
        except Exception as e:
            print(f"  ! 자동 평가 실패 ({label}): {type(e).__name__}: {str(e)[:150]}")
            return None
        try:
            cost = self.cost.text_cost(getattr(r, "usage", None), da["model"])
            cost["seconds"] = round(time.time() - t0, 1)
            self.cost.record_analysis_only(cost, label, label=label)
        except Exception:
            pass
        return data

    def verify_tips(self, img, pts, ends, bases, L, doubt, crops):
        """세트 사진 + 점수가 낮은 팁들(doubt, 0부터) + 그 잘린 결과 -> luna 가 본 팁 위치 {k: {"pt", "end", "base"}} (세트 사진 픽셀).
        잘린 결과가 괜찮다고 하면 그 팁은 빼요. 실패하면 {}."""
        from PIL import ImageDraw
        da = self.a.settings["design_analysis"]
        W, H = img.size
        f = min(1.0, 1536 / max(W, H))
        im = img.convert("RGB").resize((max(1, round(W * f)), max(1, round(H * f))))
        d = ImageDraw.Draw(im)
        r = max(9, int(0.09 * L * f))
        font = _price_font(int(r * 1.4))
        for k, (x, y) in enumerate(pts):          # 번호표: 팁 뿌리 너머(팁을 가리지 않게)
            b = bases[k]
            if b:
                lx, ly = b[0] + (b[0] - x) * 0.35, b[1] + (b[1] - y) * 0.35
            else:
                lx, ly = x, y + 0.65 * L
            lx, ly = min(max(lx * f, r), im.width - r), min(max(ly * f, r), im.height - r)
            d.ellipse((lx - r, ly - r, lx + r, ly + r), fill=(220, 30, 60))
            d.text((lx, ly), str(k + 1), fill="white", font=font, anchor="mm")
        nums = [k + 1 for k in doubt]
        content = [{"type": "input_text", "text": (
            f"Image 1 = the tip set with red number labels. Check tips {nums}. The next images are the automatic crops "
            f"of those tips in the same order: " + ", ".join(f"image {i + 2} = crop of tip {n}" for i, n in enumerate(nums))
            + ".")},
            {"type": "input_image", "image_url": "data:image/jpeg;base64," + b64_jpeg(im, 90), "detail": "high"}]
        side = int(da.get("tip_check_size") or 768)    # settings.yaml design_analysis.tip_check_size (예전 384)
        for c in crops:
            cc = c.convert("RGB"); cc.thumbnail((side, side))
            content.append({"type": "input_image", "image_url": "data:image/jpeg;base64," + b64_jpeg(cc, 88),
                            "detail": "high"})
        kw = dict(model=da["model"], instructions=TIP_VERIFY_INSTRUCTIONS, max_output_tokens=4000,
                  input=[{"role": "user", "content": content}],
                  text={"format": {"type": "json_schema", "name": "tip_check", "schema": TIP_VERIFY_SCHEMA, "strict": True}})
        t0 = time.time()
        r_ = self._responses(kw, da["model"], "low")
        data = json.loads(r_.output_text)
        try:
            cost = self.cost.text_cost(getattr(r_, "usage", None), da["model"])
            cost["seconds"] = round(time.time() - t0, 1)
            self.cost.record_analysis_only(cost, "(팁 다시 확인)", label="(팁 다시 확인)")
        except Exception:
            pass
        out = {}
        ok = lambda q: isinstance(q, list) and len(q) == 2 and all(0.0 <= float(v) <= 1.0 for v in q)
        for it in data.get("tips") or []:
            k = int(it.get("number", 0)) - 1
            if k not in doubt:
                continue                           # crop_ok 라고 해도 위치로 다시 잘라 보고 점수로 골라요
            c, e, b = it.get("center"), it.get("free_edge"), it.get("base")
            if not (ok(c) and ok(e) and ok(b)):
                continue
            px = lambda q: (float(q[0]) * W, float(q[1]) * H)
            out[k] = {"pt": px(c), "end": px(e), "base": px(b)}
            print(f"  [팁 다시 확인] {k + 1}번 팁: " + ("luna: 괜찮음" if it.get("crop_ok") else it.get("problem_ko", "")))
        print(f"  (luna 팁 다시 확인: 팁 {nums} -> 고칠 팁 {[k + 1 for k in out]}, {time.time() - t0:.1f}초)")
        return out

    def _ref_sheet_content(self):
        """inspect_set 에 붙이는 nail_ref 표본 한 장 (luna 가 세트와 가장 닮은 표본을 골라요). 표본이 없으면 []."""
        if not (NAIL_REF_USE or NAIL_REF_ONLY):
            return []
        if not hasattr(self, "_ref_sheet_b64"):
            sh = nail_ref_sheet()
            self._ref_sheet_b64 = b64_jpeg(sh, 90) if sh is not None else None
        if not self._ref_sheet_b64:
            return []
        return [{"type": "input_text", "text": "Image 2: numbered nail OUTLINE SAMPLES (black silhouettes) for ref_sample."},
                {"type": "input_image", "image_url": "data:image/jpeg;base64," + self._ref_sheet_b64, "detail": "low"}]

    def measure_tips(self, crops):
        """잘라 세운 팁 사진들 -> luna 가 잰 팁마다 {k: {"free_edge": (x, y) px, "base": (x, y) px, "width": px}} (사진 픽셀).
        팁 사진 여러 장을 한 번에 (세트당 1번 호출). 실패하면 {}."""
        da = self.a.settings["design_analysis"]
        content = [{"type": "input_text", "text": f"{len(crops)} tip images, numbered 1 to {len(crops)} in order."}]
        for i, c in enumerate(crops):
            cc = c.convert("RGB").copy(); cc.thumbnail((512, 512))
            content += [{"type": "input_text", "text": f"Image {i + 1}:"},
                        {"type": "input_image", "image_url": "data:image/jpeg;base64," + b64_jpeg(cc, 88), "detail": "high"}]
        kw = dict(model=da["model"], instructions=TIP_MEASURE_INSTRUCTIONS, max_output_tokens=3000,
                  input=[{"role": "user", "content": content}],
                  text={"format": {"type": "json_schema", "name": "tip_axis", "schema": TIP_MEASURE_SCHEMA, "strict": True}})
        t0 = time.time()
        r = self._responses(kw, da["model"], "low")
        data = json.loads(r.output_text)
        try:
            cost = self.cost.text_cost(getattr(r, "usage", None), da["model"])
            cost["seconds"] = round(time.time() - t0, 1)
            self.cost.record_analysis_only(cost, "(팁 축 재기)", label="(팁 축 재기)")
        except Exception:
            pass
        out = {}
        ok2 = lambda q: isinstance(q, list) and len(q) == 2 and all(isinstance(v, (int, float)) for v in q)
        for it in data.get("tips") or []:
            k = int(it.get("number", 0)) - 1
            if not (0 <= k < len(crops)) or not it.get("visible", True):
                continue
            if not (ok2(it.get("free_edge")) and ok2(it.get("base"))):
                continue
            W, H = crops[k].size
            cl = lambda v: max(0.0, min(1.0, float(v)))
            out[k] = {"free_edge": (cl(it["free_edge"][0]) * W, cl(it["free_edge"][1]) * H),
                      "base": (cl(it["base"][0]) * W, cl(it["base"][1]) * H),
                      "width": cl(it.get("width") or 0) * W}
        print(f"  (luna 팁 축 재기: {len(out)}/{len(crops)}개, {time.time() - t0:.1f}초)")
        return out

    def inspect_set(self, img):
        """세로로 세워 자른 세트 사진 1장 -> luna 가 본 {free_edge_at_top, shape, length, tips[{x, top, bottom, w}],
        reference, note_ko} (좌표는 이 사진 기준 0~1). 실패하면 예외."""
        da = self.a.settings["design_analysis"]
        im = img.convert("RGB").copy(); im.thumbnail((1024, 1024))
        refs = [(i + 1, n) + nail_ref_label(n) for i, (n, _) in enumerate(load_nail_refs())] if NAIL_REF_ONLY else []
        refs = [r for r in refs if r[2] and r[3]]
        instr = SET_INSPECT_INSTRUCTIONS
        if refs:      # 표본 중 하나로만: 모양 · 길이 = 고른 표본의 것
            instr += (" IMPORTANT: the numbered OUTLINE SAMPLES are the ONLY allowed nail shapes. ref_sample MUST be "
                      f"one of 1-{len(refs)} (never 0): the sample whose outline is closest to this set. Samples: "
                      + "; ".join(f"{i} = {s} / {l}" for i, _, s, l in refs)
                      + ". Set shape and length EXACTLY to the chosen sample's values.")
        kw = dict(model=da["model"], instructions=instr, max_output_tokens=8000,      # 팁마다 디자인 배치까지 받아요
                  input=[{"role": "user", "content": [
                      {"type": "input_text", "text": "Inspect this nail tip set."},
                      {"type": "input_image", "image_url": "data:image/jpeg;base64," + b64_jpeg(im, 90), "detail": "high"}]
                      + self._ref_sheet_content()}],
                  text={"format": {"type": "json_schema", "name": "set_inspect", "schema": SET_INSPECT_SCHEMA,
                                   "strict": True}})
        t0 = time.time()
        r = self._responses(kw, da["model"], "low")
        data = json.loads(r.output_text)
        if refs:
            sn = snap_nail_ref(data.get("shape"), data.get("length"), data.get("ref_sample"))
            li = lambda v: _NAIL_REF_LENGTHS.index(v) if v in _NAIL_REF_LENGTHS else 1
            if sn and data.get("length") in _NAIL_REF_LENGTHS and abs(li(sn[3]) - li(data["length"])) >= 2:
                s2 = snap_nail_ref(data.get("shape"), data.get("length"), 0)   # 예: 짧은 팁에 long 표본 -> 가장 짧은 표본
                print(f"  ! luna 가 고른 표본 {sn[1]} 은 팁 길이({data['length']})와 너무 달라서 {s2[1]} 을 써요")
                sn = s2
            if sn:
                if sn[0] != int(data.get("ref_sample") or 0):
                    print(f"  ! luna 표본 번호 {data.get('ref_sample')} 가 맞지 않아서 "
                          f"{data.get('shape')} / {data.get('length')} 에 가장 가까운 표본 {sn[0]}번을 써요")
                data.update(luna_shape=data.get("shape"), luna_length=data.get("length"),   # 팁 자르기용 (luna 가 본 그대로)
                            ref_sample=sn[0], ref_name=sn[1], shape=sn[2], length=sn[3])
        try:
            cost = self.cost.text_cost(getattr(r, "usage", None), da["model"])
            cost["seconds"] = round(time.time() - t0, 1)
            self.cost.record_analysis_only(cost, "(세트 확인)", label="(세트 확인)")
        except Exception:
            pass
        return data

    def split_sheet(self, img, effort=None, expected_sets=0, known_sets=0):
        """⓪ 팁 모음 사진 1장 -> 세트 목록 [{tips:[{x,y}], tip_length, complete, summary_ko}], 비용 dict.
        세트 사진이 아니면 빈 목록. expected_sets = 추가 요청에 적은 총 세트 수 (0 = 모름) -> 다르면 멈춰요.
        known_sets = 같은 사진(돌리기 전)에서 이미 '더 찾기'까지 해서 찾은 세트 수 (0 = 없음).
          처음 찾기에서 그만큼 찾으면 '더 찾기'를 다시 하지 않아요 (같은 사진을 두 번 확인했어요 · 멈추는 기준은 아니에요)."""
        sh = self.a.settings["sheet"]
        effort = effort if effort in REASONING else sh["reasoning_effort"]
        sets, cost = self._split_once(img, effort, expected_sets=expected_sets)
        rounds = 0
        while sets and rounds < SPLIT_MORE_ROUNDS:      # 찾은 세트를 하얗게 가리고 남은 세트를 더 찾아요
            remaining = max(0, expected_sets - len(sets)) if expected_sets else 0
            if expected_sets and remaining == 0:
                break
            if not expected_sets and known_sets and len(sets) >= known_sets:
                print(f"  세트 더 찾기 생략: 돌리기 전 사진에서 찾은 {known_sets}세트를 모두 다시 찾았어요")
                break
            rounds += 1
            more, c2 = self._split_once(cover_found_sets(img, sets), effort, SPLIT_MORE_TEXT, quiet=True,
                                        expected_sets=remaining)
            if c2.get("usd") is not None and cost.get("usd") is not None:
                cost["usd"] += c2["usd"]
            cost["seconds"] = round(cost.get("seconds", 0) + c2.get("seconds", 0), 1)
            add = new_sets_only(sets, more, aspect=img.size[1] / max(1, img.size[0]))
            print(f"  세트 더 찾기 {rounds}번째 (찾은 세트 가리고): 새 세트 {len(add)}개")
            if not add:
                break
            sets = sets + add
        if rounds:
            print(f"  -> 세트 모두 {len(sets)}개")
        aspect = img.size[1] / max(1, img.size[0])
        sets = drop_duplicate_sets(sets, aspect=aspect)      # 같은 줄을 두 세트로 답한 중복 빼기 (비용 0)
        sets = regroup_sets_by_gaps(sets, aspect=aspect)     # 팁 간격으로 세트 경계 확인 (비용 0)
        if expected_sets and len(sets) != expected_sets:
            raise UserError(422, f"세트를 {len(sets)}개로 인식했지만 프롬프트에 적은 세트 수는 {expected_sets}개예요. "
                            "세트를 잘못 배정하지 않도록 생성을 멈췄습니다. 사진과 세트 수를 확인해 다시 시도해 주세요.",
                            "INVALID_REQUEST")
        return sets, cost

    def _split_once(self, img, effort=None, text="Find the nail tip sets.", quiet=False, expected_sets=0):
        import openai
        da, sh = self.a.settings["design_analysis"], self.a.settings["sheet"]
        effort = effort if effort in REASONING else sh["reasoning_effort"]
        im = img.copy(); im.thumbnail((1536, 1536))
        buf = io.BytesIO(); im.save(buf, "JPEG", quality=90)
        kw = dict(model=da["model"], instructions=SPLIT_INSTRUCTIONS, max_output_tokens=16000,
                  input=[{"role": "user", "content": [
                      {"type": "input_text", "text": (f"{text} Return exactly {expected_sets} complete sets."
                                                      if expected_sets else text)},
                      {"type": "input_image", "image_url": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode(),
                       "detail": "high"}]}],
                  text={"format": {"type": "json_schema", "name": "tip_sets", "schema": SPLIT_SCHEMA, "strict": True}})
        t0 = time.time()
        try:
            r = self._responses(kw, da["model"], effort)
            data = json.loads(r.output_text)
        except openai.AuthenticationError:
            raise UserError(500, "OpenAI API 키가 올바르지 않아요 (.env 확인)", "UPSTREAM_AUTH")
        except openai.RateLimitError as e:
            raise UserError(429, "OpenAI 사용량/요금 한도에 걸렸어요. 잠시 후 다시 시도하세요.", "RATE_LIMITED") from e
        except Exception as e:
            print("  ! 세트 나누기 실패" + ("" if quiet else " -> 사진 전체를 1개로") + f": {type(e).__name__}: {str(e)[:200]}")
            return [], {"usd": 0.0}
        cost = self.cost.text_cost(getattr(r, "usage", None), da["model"])
        cost["seconds"] = round(time.time() - t0, 1)
        self.cost.record_analysis_only(cost, "(세트 나누기)", label="(세트 나누기)")
        sets = data.get("sets") or [] if data.get("is_tip_sheet") else []
        print(f"  세트 나누기 ({da['model']}, effort {effort or '기본'}): {len(sets)}세트"
              f" (온전한 {sum(1 for x in sets if x.get('complete'))})  {cost['seconds']}초"
              f"  {fmt_cost(cost['usd'], cost['usd'] * self.cost.krw if cost['usd'] is not None and self.cost.krw else None)}")
        return sets, cost

    def analyze_design(self, raw_bytes, design, effort=None, tipset=False, tip_images=None):
        """-> (생성에 쓸 디자인 참고 이미지, 인식 결과 dict 또는 None). 같은 사진은 다시 돈 내지 않게 기억해요.
        tip_images: 팁 세트일 때 팁을 하나씩 자른 사진(왼쪽부터, 둘레는 하얗게) -> luna 에 1~5번으로 함께 보여줘요
        effort: 이번 요청의 Reasoning effort (None/"" = settings.yaml design_analysis.reasoning_effort)
        장면 사진(nailhand) 중에서 고르고 음료 색 · 배경도 정해요"""
        import hashlib
        cfg = self.a.settings["design_analysis"]
        if not cfg["enabled"]:
            return design, None
        cfg = dict(cfg, reasoning_effort=effort if effort in REASONING else cfg["reasoning_effort"], tipset=bool(tipset))
        # 같은 사진이라도 effort / 팁 세트 여부가 다르면 다시 인식해요
        key = (hashlib.sha256(raw_bytes).hexdigest() + ":" + (cfg["reasoning_effort"] or "default") + ":scene"
               + (":tips2" if tipset else ""))
        # 같은 사진을 동시에 두 번 분석하지 않게 (업로드 때 미리 분석 중에 버튼을 누른 경우 등)
        with self.analysis_lock:
            ev = self.analysis_pending.get(key)
            mine = ev is None and key not in self.analysis_cache
            if mine:
                self.analysis_pending[key] = threading.Event()
        if ev is not None:
            ev.wait(timeout=120)
        try:
            return self._analyze(key, design, cfg, fresh=mine, tip_images=tip_images)
        finally:
            if mine:
                with self.analysis_lock:
                    self.analysis_pending.pop(key).set()

    def _thumb_shown(self, scene_id):
        """레퍼런스 장면에 엄지 손톱이 보이는지 (hand_info/nailhand/thumb_visible.json -> ref_hands)"""
        return any(1 in (h.get("nails") or {}) for h in (self.ref_hands(scene_id) or []))

    def _scene_choice_part(self, instructions, content, tipset=False):
        """장면 사진 중에서 고르고 음료 색 · 배경까지 (같은 호출).
        팁 세트면 후보마다 [thumb visible] 표시 + '엄지에 입체 장식이면 엄지 보이는 장면 먼저' 안내 (THUMB_SCENE_EN)"""
        pool = self.scene_hands
        if not self.scene_url:
            return instructions + (" Set hand_index=0 and hand_reason_ko=''. Still fill scene_drink_en, "
                                   "scene_background_en and scene_ko for a drink photo matching this design."), content
        n = len(pool)
        cats = "; ".join(dict.fromkeys(
            f"{s['category']} ({s['keywords']})" if s["keywords"] else s["category"] for s in pool))
        thumb = (lambda s: " [thumb visible]" if self._thumb_shown(s["id"]) else "") if tipset else (lambda s: "")
        labels = ", ".join(f"{i + 1}=[{s['category']}] {s['title']}{thumb(s)}" for i, s in enumerate(pool))
        content = content + [{"type": "input_text", "text": f"Image 2: the {n} candidate scene photos."},
                             {"type": "input_image", "image_url": self.scene_url, "detail": "high"}]
        return (instructions + SCENE_CHOICE_INSTRUCTIONS.format(n=n, cats=cats, labels=labels)
                + (THUMB_SCENE_EN if tipset else "")), content

    @staticmethod
    def _tip_images_part(instructions, content, tip_images, height=480):
        """팁을 하나씩 (둘레 하얗게) -> 손가락별로 나눠 인식이 잘되게.
        height = 팁 높이 px (settings.yaml design_analysis.tip_chart_height, 예전 320). 팁은 원본 해상도에서 자른 것이라
        낮게 두면 그 해상도를 다시 줄여 버려요"""
        try:
            ch = tip_chart(tip_images, korean=False, height=height)
            ch.thumbnail((2048, 2048))
            content = content + [{"type": "input_text", "text": "Final image: the same tips of the sharp row, cut out one "
                                  "by one in left-to-right order (1 = leftmost ... 5 = rightmost)."},
                                 {"type": "input_image", "image_url": "data:image/jpeg;base64," + b64_jpeg(ch, 90),
                                  "detail": "high"}]
            return instructions + TIP_ONE_BY_ONE_EN, content
        except Exception as e:
            print(f"  ! 팁 하나씩 사진을 만들지 못했어요 (세트 사진만 보내요): {type(e).__name__}: {e}")
            return instructions, content

    def _analysis_request(self, design, cfg, tip_images):
        content = [{"type": "input_text", "text": "Analyze the nail design in this photo."},
                   {"type": "input_image", "image_url": "data:image/jpeg;base64," + b64_jpeg(design, 90),
                    "detail": "high"}]
        instructions = ANALYSIS_INSTRUCTIONS + (TIPSET_INSTRUCTIONS if cfg.get("tipset") else "")
        instructions, content = self._scene_choice_part(instructions, content, tipset=bool(cfg.get("tipset")))
        if cfg.get("tipset") and tip_images:
            instructions, content = self._tip_images_part(instructions, content, tip_images,
                                                          height=int(cfg.get("tip_chart_height") or 480))
        return dict(model=cfg["model"], instructions=instructions, max_output_tokens=4000,
                    input=[{"role": "user", "content": content}],
                    text={"format": {"type": "json_schema", "name": "nail_design", "schema": SCENE_ANALYSIS_SCHEMA,
                                     "strict": True}})

    def _new_analysis(self, key, design, cfg, tip_images):
        """인식 모델을 불러 새로 인식 -> 인식 결과 dict. 실패하면 None (사진을 그대로 써요)."""
        import openai
        kw = self._analysis_request(design, cfg, tip_images)
        t0 = time.time()
        try:
            r = self._responses(kw, cfg["model"], cfg["reasoning_effort"])
            data = json.loads(r.output_text)
        except openai.AuthenticationError:
            raise UserError(500, "OpenAI API 키가 올바르지 않아요 (.env 확인)", "UPSTREAM_AUTH")
        except Exception as e:
            # 인식이 실패해도 생성은 계속해요 (사진을 그대로 참고 이미지로 사용)
            print(f"  ! 디자인 인식 실패 -> 사진을 그대로 써요: {type(e).__name__}: {str(e)[:200]}")
            return None
        an = {**data, **self.cost.text_cost(getattr(r, "usage", None), cfg["model"]),
              "seconds": round(time.time() - t0, 1), "key": key, "unbilled": True, "tipset": bool(cfg.get("tipset")),
              "reasoning_effort": cfg["reasoning_effort"] or ""}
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
            krw = an["usd"] * self.cost.krw if an["usd"] is not None and self.cost.krw else None
            print(f"    인식 토큰: 입력 {an['input']:,} / 출력 {an['output']:,} (추론 {an['reasoning']:,})"
                  f"  비용 {fmt_cost(an['usd'], krw)}  {an['seconds']}초")

    @staticmethod
    def _crop_reference(design, an):
        """인식한 '디자인이 가장 잘 보이는 부분'만 잘라 참고 이미지로 (settings.yaml design_analysis.crop_reference)"""
        b = an["best_region"]
        x0, y0, x1, y1 = (max(0.0, min(1.0, float(b[k]))) for k in ("x0", "y0", "x1", "y1"))
        if not (x1 - x0 > 0.05 and y1 - y0 > 0.05 and (x1 - x0) * (y1 - y0) < 0.95):
            return design
        W, H = design.size
        px, py = (x1 - x0) * 0.14, (y1 - y0) * 0.14          # 여유 (긴 손톱 끝이 잘리지 않게)
        box = (int(max(0, x0 - px) * W), int(max(0, y0 - py) * H),
               int(min(1, x1 + px) * W), int(min(1, y1 + py) * H))
        if min(box[2] - box[0], box[3] - box[1]) < 96:
            return design
        an["crop"] = box
        return design.crop(box)

    def _analyze(self, key, design, cfg, fresh, tip_images=None):
        if key in self.analysis_cache:
            an = dict(self.analysis_cache[key], cached_result=True)
        elif not fresh:
            return design, None        # 앞선 분석이 실패했어요 -> 사진 그대로
        else:
            an = self._new_analysis(key, design, cfg, tip_images)
            if an is None:
                return design, None
        self._print_analysis(an)
        if not an["has_nails"] and cfg["reject_if_no_nails"]:
            raise UserError(422, f"사진에서 네일 디자인을 찾지 못했어요. 손톱이 잘 보이는 사진을 올려 주세요. ({an['summary_ko']})",
                            "NO_NAILS_DETECTED")
        ref = design
        if cfg["crop_reference"] and an["has_nails"]:
            ref = self._crop_reference(design, an)
        return ref, an
