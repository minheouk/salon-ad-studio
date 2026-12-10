"""결과 자동 검수 (손가락 판정 · 색 차이 · 틀린 손가락만 다시 그리기) + 평가 지표."""
import base64
import io

from nailshot.config import FINGER_KEYS, FINGERS, TIP_BG_COLOR, UserError, _RetryFixedSize
from nailshot.geometry import box_part
from nailshot.images import b64_jpeg, png_bytes
from nailshot.paste import paste_tips, tip_flat
from nailshot.prompts_luna import (
    EVAL_CROP_INSTRUCTIONS,
    EVAL_CROP_SCHEMA,
    EVAL_DETECT_INSTRUCTIONS,
    EVAL_DETECT_SCHEMA,
    EVAL_FINGER_INSTRUCTIONS,
    EVAL_FINGER_LABELED_EN,
    EVAL_FINGER_SCHEMA,
    EVAL_JUDGE,
)
from nailshot.report import box_iou_dice, run_check, run_report_used, seen_tip
from nailshot.scene_guide import nail_guide_image
from nailshot.sheet import _price_font

# ---------------------------------------------------------------------------------------------- 자동 검수 (⑤)
# 장면 결과마다 luna 손가락 판정 + 손톱 색 차이(ΔE) -> 후보 중 최선 채택 -> 그래도 틀린 손가락만 다시 그려 그 자리만 합성
#   settings.yaml banner.auto_check · check_candidates · check_early_stop · check_retries · check_delta_e
AUTO_CHECK = {"auto_check": True, "check_candidates": 1, "check_early_stop": True, "check_retries": 0,
              "check_delta_e": 0.0, "check_fix_crop": True}


FIX_PASS_EN = (
    " FIX PASS - THIS OVERRIDES THE EDITS ABOVE: image 1 is now an almost finished result. Its background, drink, "
    "hand and every other nail are FINAL - keep them exactly as they are. The nail(s) of {names} had the WRONG design, "
    "so the program removed them and laid the CORRECT tip flat on each of them: {refs}. Keep exactly that laid design "
    "on that finger - never change it back, never take a design from a neighbouring finger - and only make it look "
    "naturally worn: the tip set's nail shape, its length up to its dot in the nail guide, this finger's angle, "
    "curvature, light and gloss, and no cut-out edges, seams or smudges. Never add, remove, split or move a finger "
    "or a nail - the hand keeps exactly the same fingers and the same number of nails as in image 1. "
    "Do not touch anything else.")


FIX_CROP_EN = (
    " CLOSE-UP: image 1 is only a close-up crop of the result around these nails{guide} - it is not the whole photo. "
    "Keep the crop exactly as it is (same framing, size and position of everything) and repaint only those nails.")


FIX_CROP_PAD = 0.25          # 잘라서 다시 그릴 때 손톱 영역 둘레 여유 (영역 크기 대비)

FIX_CROP_MIN = 1024          # 잘라 보낼 그림의 긴 변 최소 px (작으면 키워 보내고, 받은 그림은 다시 줄여 합성)

FIX_CROP_MIN_PIXELS = 655360  # 잘라 보낼 그림의 최소 픽셀 수 (너무 작으면 이미지 모델이 크기 오류를 내요)


def fix_crop_box(mask, W, H, pad=FIX_CROP_PAD):
    """다시 그릴 손톱 마스크 -> 자를 상자 (x0, y0, x1, y1) 또는 None (거의 전체면 None = 통째로)."""
    import numpy as np
    ys, xs = np.nonzero(mask)
    if not len(xs):
        return None
    x0, x1, y0, y1 = int(xs.min()), int(xs.max()) + 1, int(ys.min()), int(ys.max()) + 1
    px, py = int((x1 - x0) * pad) + 24, int((y1 - y0) * pad) + 24
    x0, y0, x1, y1 = max(0, x0 - px), max(0, y0 - py), min(W, x1 + px), min(H, y1 + py)
    if (x1 - x0) * (y1 - y0) > 0.7 * W * H:
        return None
    return x0, y0, x1, y1


def auto_check_cfg(settings):
    """settings.yaml banner 의 자동 검수 설정 -> dict 또는 None (꺼짐)."""
    bn = (settings or {}).get("banner", {}) or {}
    c = {k: bn.get(k, v) for k, v in AUTO_CHECK.items()}
    if not c["auto_check"]:
        return None
    try:
        c["check_candidates"] = max(1, min(4, int(c["check_candidates"])))
        c["check_retries"] = max(0, min(2, int(c["check_retries"])))
        c["check_delta_e"] = float(c["check_delta_e"])
    except (TypeError, ValueError):
        c.update(check_candidates=1, check_retries=1, check_delta_e=0.0)
    if c["check_candidates"] == 1 and c["check_retries"] == 0 and not run_report_used():
        # 후보 1장 · 다시 그리기 0번이면 검수해도 그림이 바뀌지 않아요 (판정은 보고서 숫자로만 쓰여요).
        # 그 숫자를 아무도 안 쓰면(서비스 서빙: 엑셀 저장 X · Langfuse 키 X) luna 를 부르지 않아요 (세트마다 몇 초 절약)
        return None
    return c


def nail_region_mask(W, H, g, end=None, shrink=1.0, grow=1.0):
    """손톱 자리(geo, 비율) -> 0/255 마스크 (H x W). 윤곽 = box.corners (없으면 tip · base · w 직사각형).
    end = 끝점(비율): 끝쪽 변을 거기까지 늘려요. shrink < 1 = 가운데로 줄인 안쪽만, grow > 1 = 둘레를 넓혀요."""
    import math

    import cv2
    import numpy as np
    bx, by = g["base"][0] * W, g["base"][1] * H
    tx, ty = g["tip"][0] * W, g["tip"][1] * H
    L = math.hypot(tx - bx, ty - by)
    m = np.zeros((H, W), np.uint8)
    if L < 2:
        return m
    ux, uy = (tx - bx) / L, (ty - by) / L
    corners = (g.get("box") or {}).get("corners")
    if corners and len(corners) == 4:
        P = np.array([(x * W, y * H) for x, y in corners], np.float64)    # 뿌리1, 뿌리2, 끝2, 끝1
    else:
        hw = max(3.0, float(g.get("w") or 0) * W / 2 or L * 0.3)
        nx, ny = -uy * hw, ux * hw
        P = np.array([(bx + nx, by + ny), (bx - nx, by - ny), (tx - nx, ty - ny), (tx + nx, ty + ny)], np.float64)
    if end is not None:
        ex, ey = end[0] * W, end[1] * H
        ext = (ex - tx) * ux + (ey - ty) * uy           # 끝점까지 손톱 방향으로 더 가는 거리 (짧으면 음수)
        if ext > 0:
            P[2] += (ux * ext, uy * ext)
            P[3] += (ux * ext, uy * ext)
    c = P.mean(axis=0)
    f = shrink * grow
    P = c + (P - c) * f
    cv2.fillPoly(m, [np.round(P).astype(np.int32)], 255)
    return m


def _lab_median(rgb, mask):
    """RGB 배열 + 마스크 -> 중앙값 Lab (L 0~100, a/b -128~127) 또는 None (픽셀이 너무 적으면)."""
    import cv2
    import numpy as np
    if mask is None or int((mask > 0).sum()) < 30:
        return None
    lab = cv2.cvtColor(rgb.astype(np.uint8), cv2.COLOR_RGB2LAB).astype(np.float64)
    v = lab[mask > 0]
    L, a, b = np.median(v[:, 0]), np.median(v[:, 1]), np.median(v[:, 2])
    return (L * 100.0 / 255.0, a - 128.0, b - 128.0)


def tip_color_lab(tip, frac=1.0):
    """팁 사진(손톱 끝이 위) -> 뿌리쪽 frac 만큼의 디자인 픽셀 중앙값 Lab. 결과 손톱 상자(지금 손톱 = 큐티클 쪽)와 비교용."""
    import numpy as np
    rgb = np.asarray(tip_flat(tip).convert("RGB"))
    H, W = rgb.shape[:2]
    mk = tip.info.get("tip_mask") if hasattr(tip, "info") else None
    if mk is not None and getattr(mk, "shape", None) == (H, W):
        m = (np.asarray(mk) > 127).astype(np.uint8) * 255
    elif tip.mode == "RGBA":
        m = (np.asarray(tip.getchannel("A")) > 128).astype(np.uint8) * 255
    else:                                   # 단색 배경과 다른 픽셀 = 디자인
        d = np.abs(rgb.astype(np.int16) - np.array(TIP_BG_COLOR, np.int16)).max(axis=2)
        m = (d > 14).astype(np.uint8) * 255
    ys = np.nonzero(m.any(axis=1))[0]
    if len(ys) < 4:
        return None
    y0, y1 = ys[0], ys[-1]
    cut = int(round(y1 - (y1 - y0) * max(0.25, min(1.0, frac))))
    m[:max(0, cut), :] = 0
    return _lab_median(rgb, m)


def delta_e76(a, b):
    return None if a is None or b is None else float(sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5)


class CheckMixin:
    """결과 검수: luna 판정(세트 · 팁 · 손가락) + 색 차이 -> 후보 고르기 · 틀린 손가락만 다시 그리기"""

    def judge_detection(self, img, sets):
        """세트 나누기 결과 평가 -> {"markers", "tp", "fp", "fn", "real", "notes"} 또는 None."""
        from PIL import ImageDraw
        if not EVAL_JUDGE or not sets:
            return None
        im = img.convert("RGB").copy()
        im.thumbnail((1536, 1536))
        W, H = im.size
        d = ImageDraw.Draw(im)
        n = 0
        for st in sets:
            L = float(st.get("tip_length") or 0.1) * H
            r = max(7, int(0.09 * L))
            font = _price_font(int(r * 1.3))
            for tp in st.get("tips") or []:
                if "x" not in tp or "y" not in tp:
                    continue
                n += 1
                x, y = float(tp["x"]) * W, float(tp["y"]) * H
                d.ellipse((x - r, y - r, x + r, y + r), fill=(220, 30, 60), outline="white", width=2)
                d.text((x, y), str(n), fill="white", font=font, anchor="mm")
        if not n:
            return None
        data = self._judge("(평가: 팁 찾기)", EVAL_DETECT_INSTRUCTIONS, EVAL_DETECT_SCHEMA, [
            {"type": "input_text", "text": f"The detector placed {n} markers (numbered 1-{n})."},
            {"type": "input_image", "image_url": "data:image/jpeg;base64," + b64_jpeg(im, 90), "detail": "high"}])
        if not data:
            return None
        wrong = {int(k) for k in data.get("wrong_markers") or [] if 1 <= int(k) <= n}
        tp_ = n - len(wrong)
        return {"markers": n, "tp": tp_, "fp": len(wrong), "fn": max(0, int(data.get("missed_tips") or 0)),
                "real": int(data.get("real_tip_count") or 0), "notes": data.get("notes_ko", "")}

    def judge_crops(self, tips):
        """팁 하나씩 자른 결과 평가 -> [{"tip", "iou", "dice", "cut_off", "other_tip"}] 또는 None."""
        if not EVAL_JUDGE or not tips:
            return None
        content = [{"type": "input_text", "text": f"{len(tips)} crops, image 1 = tip 1 ... image {len(tips)} = tip {len(tips)}."}]
        mine = []
        for t in tips:
            raw = t.info.get("tip_raw") or t
            box = t.info.get("tip_box")
            mine.append(None if box is None else [box[0] / t.width, box[1] / t.height, box[2] / t.width, box[3] / t.height])
            cc = raw.convert("RGB").copy()
            cc.thumbnail((512, 512))
            content.append({"type": "input_image", "image_url": "data:image/jpeg;base64," + b64_jpeg(cc, 88),
                            "detail": "high"})
        data = self._judge("(평가: 팁 오리기)", EVAL_CROP_INSTRUCTIONS, EVAL_CROP_SCHEMA, content)
        if not data:
            return None
        out = []
        for it in data.get("tips") or []:
            k = int(it.get("number", 0)) - 1
            b = it.get("box") or []
            if not (0 <= k < len(tips)) or len(b) != 4:
                continue
            ref = [min(max(float(v), 0.0), 1.0) for v in b]
            iou, dice = box_iou_dice(mine[k], ref) if mine[k] else (None, None)
            out.append({"tip": k + 1, "iou": iou, "dice": dice, "cut_off": bool(it.get("cut_off")),
                        "other_tip": bool(it.get("other_tip_inside"))})
        return out

    def judge_fingers(self, result, tips, labeled=False):
        """결과 사진 평가 -> {"thumb": [같은 디자인 팁 번호들] (0 = 판단 안 함), ...} 또는 None.
        labeled = 결과 사진에 손가락 라벨(가이드)을 그려 보냈어요 -> 라벨로 손가락을 정하게 해요."""
        if not EVAL_JUDGE or result is None or not tips:
            return None
        im = result.convert("RGB").copy()
        im.thumbnail((1280, 1280))
        content = [{"type": "input_text", "text": f"Image 1 = result. Images 2-{len(tips) + 1} = tips 1-{len(tips)}."
                                                  + (EVAL_FINGER_LABELED_EN if labeled else "")},
                   {"type": "input_image", "image_url": "data:image/jpeg;base64," + b64_jpeg(im, 90), "detail": "high"}]
        for t in tips:
            cc = t.convert("RGB").copy()
            cc.thumbnail((384, 384))
            content.append({"type": "input_image", "image_url": "data:image/jpeg;base64," + b64_jpeg(cc, 88),
                            "detail": "low"})
        data = self._judge("(평가: 손가락 배정)", EVAL_FINGER_INSTRUCTIONS, EVAL_FINGER_SCHEMA, content)
        if not data:
            return None
        out = {}
        for f in data.get("fingers") or []:
            if f.get("finger"):
                nums = [int(x) for x in (f.get("tip_numbers") or []) if int(x or 0) > 0]
                best = int(f.get("tip_number") or 0)
                out[f["finger"]] = ([best] if best else []) + [x for x in nums if x != best]
        return out

    def check_scene(self, img, tips_all, fingers, geo, ends, de_max, step):
        """장면 결과(이미지 1 과 같은 틀) 검수 -> {"fails": [손가락], "rows": [...], "seen": {...}, "de": {손가락: ΔE}}.
        실패 = luna 가 본 팁 번호가 그 손가락 번호와 다름(0 = 안 보임 · 어느 팁도 아님 포함) 또는 색 차이 ΔE > de_max."""
        import numpy as np
        names = ["thumb", "index", "middle", "ring", "little"]
        ko = ["엄지", "검지", "중지", "약지", "새끼"]
        rgb = np.asarray(img.convert("RGB"))
        H, W = rgb.shape[:2]
        lab_img = nail_guide_image(img, [geo], fingers) if geo else None     # 손가락 라벨 (luna 가 헷갈리지 않게)
        seen = self.judge_fingers(lab_img or img, tips_all, labeled=lab_img is not None) if tips_all else None
        end_of = {e["finger"]: e for e in (ends or []) if e["hand"] == 0}
        fails, rows, des = [], [], {}
        for k in fingers:
            why = []
            got = seen_tip(seen, names[k - 1], k) if seen else None
            if seen is not None and got != k:
                why.append("디자인 다른 팁" if got else "디자인 안 보임/불일치")
            de = None
            g = (geo or {}).get(k)
            t = tips_all[k - 1] if tips_all and k - 1 < len(tips_all) else None
            if g is not None and t is not None and not box_part(g):
                e = end_of.get(k)
                frac = 1.0 / e["x_now"] if e and e.get("x_now") else 1.0
                de = delta_e76(_lab_median(rgb, nail_region_mask(W, H, g, shrink=0.6)), tip_color_lab(t, frac))
                if de is not None:
                    des[k] = round(de, 1)
                    if de_max > 0 and de > de_max:         # 0 = 기록만 (판정에는 안 써요)
                        why.append(f"색 차이 {de:.0f}")
            if why:
                fails.append(k)
            rows.append({"단계": step, "손가락": ko[k - 1], "넣어야 할 팁": k,
                         "luna가 본 팁": got if got else ("판정 실패" if seen is None else "안 보임/불일치"),
                         "색 차이 ΔE": None if de is None else round(de, 1),
                         "ΔE 기준": de_max if de_max > 0 else "기록만",
                         "통과": not why, "이유": ", ".join(why)})
        print(f"  [검수 {step}] " + (" · ".join(f"{ko[k - 1]} {('OK' if k not in fails else 'X')}"
                                             + (f"(ΔE {des[k]:.0f})" if k in des else "") for k in fingers))
              + (" (luna 판정 실패 - 색 차이만 봤어요)" if seen is None else ""))
        return {"fails": fails, "rows": rows, "seen": seen, "de": des}

    def _ac_call(self, ac, kw_, label):
        """자동 검수용 그림 한 장 더 (비용 · 시간은 ac 에 모아요) -> 장면 크기 그림"""
        from PIL import Image
        k2 = {k: v for k, v in kw_.items() if k not in ("stream", "partial_images")}
        b64, usage, ms = self._image_call(k2)
        ac.extra_ms += ms
        ac.extra.append(self.cost.record(usage, self.model, k2["quality"], k2.get("complexity"), f"{ac.cw}x{ac.ch}",
                                         ms / 1000, label))
        im = Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB")
        return im if im.size == (ac.cw, ac.ch) else im.resize((ac.cw, ac.ch), Image.LANCZOS)

    def _ac_check(self, ac, im, label):
        return self.check_scene(im, ac.tips_all, ac.fingers, ac.geo, ac.ends, ac.de_max, label)

    def _ac_candidates(self, ac, refined):
        """후보 여러 장 -> 검수 결과 목록 [(그림, 검수)]"""
        cfg = ac.cfg
        cands = [(refined, self._ac_check(ac, refined, "후보1"))]
        while len(cands) < cfg["check_candidates"]:
            if cfg["check_early_stop"] and not cands[-1][1]["fails"]:
                break
            n = len(cands) + 1
            print(f"  (자동 검수: 후보 {n} 만드는 중)")
            im = self._ac_call(ac, ac.kw, f"scene:{ac.tag} 후보{n}")
            cands.append((im, self._ac_check(ac, im, f"후보{n}")))
        return cands

    @staticmethod
    def _fail_mask(ac, fails):
        """틀린 손가락 자리(끝점까지 늘린 손톱 + 둘레) 마스크"""
        import numpy as np
        m = np.zeros((ac.ch, ac.cw), np.uint8)
        end_of = {e["finger"]: e["end"] for e in (ac.ends or []) if e["hand"] == 0}
        for k in fails:
            g = (ac.geo or {}).get(k)
            if g:
                m = np.maximum(m, nail_region_mask(ac.cw, ac.ch, g, end_of.get(k), grow=1.35))
        return m

    @staticmethod
    def _fix_prefill(ac, best, m, fails):
        """틀린 손톱 (늘어난 부분까지) 지우고 팁을 미리 붙인 그림 (실패하면 best 그대로)"""
        import cv2
        import numpy as np
        from PIL import Image
        try:
            a = np.ascontiguousarray(np.asarray(best.convert("RGB")))
            a = cv2.inpaint(a, cv2.dilate(m, np.ones((5, 5), np.uint8)), 7, cv2.INPAINT_TELEA)
            geo, tips_all = ac.geo or {}, ac.tips_all
            fk = [k for k in fails if geo.get(k) and tips_all and k - 1 < len(tips_all)]
            return paste_tips(Image.fromarray(a), {k: geo[k] for k in fk}, [tips_all[k - 1] for k in fk], fk,
                              light_src=best)
        except Exception as e:
            print(f"  ! 다시 그리기 전 팁 붙이기 실패 - 그대로 보내요: {type(e).__name__}: {e}")
            return best

    @staticmethod
    def _fix_prompt(ac, fails):
        names = ", ".join(f"the {FINGERS[k - 1]}" for k in fails)
        idx_of = {fname: n_ for n_, (fname, _, _) in enumerate(ac.kw["image"], start=1)}
        refs = "; ".join(f"the {FINGERS[k - 1]} gets tip {k}"
                         + (f", the design shown in image {idx_of[f'worn_{FINGER_KEYS[k - 1]}.png']}"
                            if f"worn_{FINGER_KEYS[k - 1]}.png" in idx_of else "")
                         for k in fails)
        return ac.prompt + FIX_PASS_EN.format(names=names, refs=refs)

    @staticmethod
    def _crop_size(box):
        """잘라 보낼 둘레 상자 -> 그리는 크기 (16 배수, 최소 픽셀 수 이상)"""
        x0, y0, x1, y1 = box
        bw_, bh_ = x1 - x0, y1 - y0
        sc = max(1.0, FIX_CROP_MIN / max(bw_, bh_), (FIX_CROP_MIN_PIXELS / (bw_ * bh_)) ** 0.5)
        sw, sh = max(256, round(bw_ * sc / 16) * 16), max(256, round(bh_ * sc / 16) * 16)
        while sw * sh < FIX_CROP_MIN_PIXELS:                     # 16 배수로 줄인 뒤에도 모자라면
            sw, sh = sw + 16, sh + 16
        return sw, sh

    @staticmethod
    def _crop_images(ac, prefill, box, sw, sh):
        """보낼 그림들을 같은 둘레로 잘라요 -> (그림 목록, 가이드 설명)"""
        from PIL import Image
        prep = lambda im: im.crop(box).resize((sw, sh), Image.LANCZOS)
        imgs, gname = [("current.png", png_bytes(prep(prefill)), "image/png")], ""
        for n_, (fname, data, mime) in enumerate(ac.kw["image"][1:], start=2):
            if fname == "nail_guide.png":         # 가이드 그림도 같은 자리로 잘라요 (좌표가 맞게)
                gim = Image.open(io.BytesIO(data)).convert("RGB")
                if gim.size != (ac.cw, ac.ch):    # 작게 보낸 가이드 -> 장면 크기로 맞춘 뒤 같은 자리로 잘라요
                    gim = gim.resize((ac.cw, ac.ch), Image.LANCZOS)
                data = png_bytes(prep(gim))
                gname = f", and image {n_} is the same crop of the nail guide"
            imgs.append((fname, data, mime))
        return imgs, gname

    def _fix_by_crop(self, ac, best, prefill, box, fix_prompt, r, who):
        """실패한 손가락 둘레만 잘라 보내요 -> 그리는 크기가 작아 빠르고 저렴. 모델이 안 받으면 None"""
        from PIL import Image
        x0, y0, x1, y1 = box
        sw, sh = self._crop_size(box)
        imgs, gname = self._crop_images(ac, prefill, box, sw, sh)
        print(f"  (자동 검수: {who} 손톱만 다시 그리기 {r + 1}회 - 둘레만 잘라 {sw}x{sh} 로)")
        k3 = {k: v for k, v in ac.kw.items() if k not in ("stream", "partial_images")}
        k3.update(prompt=fix_prompt + FIX_CROP_EN.format(guide=gname), image=imgs, size=f"{sw}x{sh}")
        try:
            b64, usage, ms_ = self._image_call(k3)
        except (UserError, _RetryFixedSize) as e:   # 잘라 보낸 크기를 모델이 안 받으면 전체로 다시
            print(f"  ! 잘라서 다시 그리기 실패 ({getattr(e, 'msg', type(e).__name__)}) - 장면 전체로 다시 그려요")
            return None
        ac.extra_ms += ms_
        ac.extra.append(self.cost.record(usage, self.model, ac.kw["quality"], ac.kw.get("complexity"),
                                         f"{sw}x{sh}", ms_ / 1000, f"scene-fix:{ac.tag} {r + 1}"))
        piece = Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB").resize((x1 - x0, y1 - y0), Image.LANCZOS)
        new = best.copy()
        new.paste(piece, (x0, y0))
        return new

    def _fix_round(self, ac, best, chk, r):
        """틀린 손가락만 다시 그려 그 자리만 합성 -> (합성한 그림, 검수) 또는 None (고칠 자리가 없으면)"""
        from PIL import Image, ImageFilter
        ko = ["엄지", "검지", "중지", "약지", "새끼"]
        m = self._fail_mask(ac, chk["fails"])
        if not m.any():
            return None
        box = fix_crop_box(m, ac.cw, ac.ch) if ac.cfg.get("check_fix_crop", True) and self.flex_size() else None
        prefill = self._fix_prefill(ac, best, m, chk["fails"])
        if prefill is not best:
            ac.dbg[f"4_fix{r + 1}_prefill"] = prefill
        fix_prompt = self._fix_prompt(ac, chk["fails"])
        who = "·".join(ko[k - 1] for k in chk["fails"])
        new = self._fix_by_crop(ac, best, prefill, box, fix_prompt, r, who) if box else None
        if new is None:
            print(f"  (자동 검수: {who} 손톱만 다시 그리기 {r + 1}회)")
            new = self._ac_call(ac, dict(ac.kw, prompt=fix_prompt,
                                         image=[("current.png", png_bytes(prefill), "image/png")] + list(ac.kw["image"][1:])),
                                f"scene-fix:{ac.tag} {r + 1}")
        feather = Image.fromarray(m).filter(ImageFilter.GaussianBlur(max(3, ac.cw // 200)))
        merged = Image.composite(new, best, feather)
        ac.dbg[f"4_fix{r + 1}_merged"] = merged
        return merged, self._ac_check(ac, merged, f"다시{r + 1}")

    @staticmethod
    def _ac_summary(cands, bi, chk, fixes, rows):
        ko = ["엄지", "검지", "중지", "약지", "새끼"]
        final_ids = {id(r_) for r_ in chk["rows"]}       # 최종 채택된 검수 결과 표시
        for r_ in rows:
            r_["최종"] = id(r_) in final_ids
        summary = {"자동 검수": "통과" if not chk["fails"] else "실패(최선 채택)", "후보 수": len(cands),
                   "고른 후보": bi + 1, "다시 그리기": fixes,
                   "실패 손가락(최종)": ", ".join(ko[k - 1] for k in chk["fails"]),
                   "색 차이 ΔE(최종)": ", ".join(f"{ko[k - 1]} {v:.0f}" for k, v in chk["de"].items())}
        run_check(rows, **summary)
        print(f"  [자동 검수] {summary['자동 검수']} · 후보 {len(cands)}장 중 {bi + 1}번 · 다시 그리기 {fixes}회"
              + (f" · 남은 실패: {summary['실패 손가락(최종)']}" if chk["fails"] else ""))
        return summary

    def _scene_auto_check(self, refined, kw, prompt, cw, ch, tips_all, fingers, geo, ends, tag, cfg):
        """후보 여러 장 -> 검수 -> 최선 채택 -> 그래도 틀린 손가락만 다시 그려 그 자리만 합성 (최대 cfg 회).
        -> (최종 그림, 추가 호출 비용 정보 목록, 추가 시간 ms, 검수 요약 dict)"""
        from types import SimpleNamespace
        ac = SimpleNamespace(kw=kw, prompt=prompt, cw=cw, ch=ch, tips_all=tips_all, fingers=fingers, geo=geo, ends=ends,
                             tag=tag, cfg=cfg, de_max=cfg["check_delta_e"], extra=[], extra_ms=0,
                             dbg={})               # dbg: outputs 에 남길 다시 그리기 과정 그림
        cands = self._ac_candidates(ac, refined)
        score = lambda c: (len(c[1]["fails"]), sum(c[1]["de"].values()) / max(1, len(c[1]["de"])))
        bi = min(range(len(cands)), key=lambda i: score(cands[i]))
        best, chk = cands[bi]
        rows = [r for _, c in cands for r in c["rows"]]
        fixes = 0
        for r in range(cfg["check_retries"]):
            if not chk["fails"]:
                break
            res = self._fix_round(ac, best, chk, r)
            if res is None:
                break
            fixes += 1
            merged, c2 = res
            rows += c2["rows"]
            if len(c2["fails"]) < len(chk["fails"]):  # 실패 손가락이 실제로 줄었을 때만 채택 (같으면 원래 그림 유지)
                best, chk = merged, c2
            else:
                print("  (다시 그려도 나아지지 않아서 원래 그림을 그대로 써요)")
        summary = self._ac_summary(cands, bi, chk, fixes, rows)
        return best, ac.extra, ac.extra_ms, {**summary, "seen": chk["seen"], "_debug": ac.dbg}
