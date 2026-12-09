"""배너 화면(POST /api/banner_stream) 한 번의 요청을 처리해요.

  ⓪ (세트 나누기) 사진마다 팁 세트를 찾아 세트 하나 = 결과 1장으로 펼쳐요 (가격을 적었으면 가격표도)
  ① 인식 모델(luna)이 디자인 인식 + 장면 사진(nailhand) 고르기
  ② 이미지 모델이 그 장면 사진의 손톱 · 음료 색 · 배경을 바꿔요 (= 완성품)
진행 상황은 SSE 이벤트로 바로바로 보내고, 요청마다 실험 보고서(엑셀)를 남겨요.
"""
import base64
import io
import json
import queue
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import api_schema as S
from PIL import Image, ImageOps

from nailshot.config import FINGER_LABELS_KO, TIP_DIR_KO, UserError
from nailshot.coord_log import LUNA_KEY, ROW_KEY, luna_coords, row_coords
from nailshot.images import clean_set_photo
from nailshot.price_sheet import assign_set_prices, price_sheet
from nailshot.progress import Progress
from nailshot.prompt_text import (
    character_dir_hints,
    raised_fingers,
    reconcile_set_checks,
    tip_3d_zones,
    tip_zone_hints,
)
from nailshot.report import RunReport, run_bind, run_note, run_unbind
from nailshot.scenes import list_scenes, scene_path
from nailshot.sheet import (
    SET_UPRIGHT,
    hi_set,
    inspect_set_safe,
    neighbor_rows,
    orient_set,
    rotate_keep,
    set_crop,
    set_tip_votes,
    sets_reading_order,
    sheet_turn,
    straighten_sheet,
    unmirror_set_photo,
)
from nailshot.tip_chart import tip_chart
from nailshot.tip_crop import TIP_HI_RECUT, tip_crops
from nailshot.tip_row import check_row
from nailshot.uploads import saved_tip_url


def data_url(img, quality=90, half=False):
    if half:
        img = img.resize((max(1, img.width // 2), max(1, img.height // 2)))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


SET_PREVIEW_QUALITY = 92
PROGRESS_TICK_SECONDS = 2      # 생성 중 진행률을 다시 계산하는 간격
# 손톱 끝 방향: 요청에 없으면 모든 사진을 '손톱 끝 = 아래'로 처리해요 (luna 로 위/아래를 판단하지 않아요).
#   손톱 끝이 위로 놓인 사진도 아래로 보고 처리해요 -> 그런 사진은 팁이 거꾸로 붙어요 (업로드 안내로 막아요)
#   "" = 예전처럼 luna 세트 확인으로 사진마다 판단
DEFAULT_USER_DIR = "down"
# 정한 방향과 luna 세트 확인이 모두 반대면 이미지 생성 전에 멈추기 (추가 호출 · 비용 없음).
# 값 = 반대쪽 표가 전체 표에서 이 비율 이상일 때 멈춤. 0 = 끔 (지금: 어느 사진이든 멈추지 않고 정한 방향으로 처리)
USER_DIR_CHECK = 0.0


def req_user_dir(req):
    """요청의 손톱 끝 방향 ("up" | "down"). 없거나 비었으면 DEFAULT_USER_DIR."""
    v = str(req.get("user_dir") or "").strip().lower()
    return v if v in ("up", "down") else DEFAULT_USER_DIR


def set_view(d, tipset):
    """모델에 보여 줄 세트 사진: 상하 거울 뒤집은 세트면 팁마다 좌우도 되돌린 사진 (팁 사진과 같은 모습), 아니면 그대로.
    팁 자르기는 뒤집은 사진(d)과 그 좌표로 하니 d 는 바꾸지 않아요."""
    return tipset.get("set_view", d) if isinstance(tipset, dict) else d


def open_upload(raw, size):
    """올린 사진 원본을 (회전 정보대로 세워) size 안으로 줄여요."""
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("RGB")
    im.thumbnail((size, size))
    return im


def _scale_pts(pts, f):
    return [(p[0] * f, p[1] * f) if p else None for p in pts]


def set_hints(crop, cr, st, hi_src, user_dir):
    """잘라낸 세트(crop)의 팁 위치 정보를 줄인 사진(cr) 좌표로 옮겨요 -> 팁 자르기(tip_crops)에 넘길 hints."""
    f = cr.width / crop.width
    hints = {"pts": [(x * f, y * f) for x, y in crop.info.get("tip_pts", [])],
             "ends": _scale_pts(crop.info.get("tip_ends", []), f),
             "bases": _scale_pts(crop.info.get("tip_bases", []), f),
             "len": crop.info.get("tip_len", 0) * f,
             "pointed": bool(st.get("pointed")),
             "shape": st.get("shape"), "length": st.get("length"),
             "wids": [w * f for w in crop.info.get("tip_wids", [])],
             "refs": list(crop.info.get("tip_refs", []))}
    if user_dir:
        hints["user_up"] = True
    hints.update(hi_set(hi_src, st, cr, crop.info.get("neighbor_rows")))
    return hints


def png_of(img):
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def _add(v):
    return 0.0 if v is None else float(v)


def known_sets_kw(model, n):
    """돌린 사진에서 다시 찾을 때: 돌리기 전에 찾은 세트 수를 알려 줘요 ('더 찾기'를 다시 안 하게).
    known_sets 를 모르는 모델(테스트용 등)에는 넘기지 않아요."""
    import inspect
    try:
        ok = "known_sets" in inspect.signature(model.split_sheet).parameters
    except (TypeError, ValueError):
        ok = False
    return {"known_sets": n} if ok and n else {}


class BannerJob:
    """요청 하나. start() 로 뒤에서 돌리고 events() 로 SSE 를 내보내요."""

    def __init__(self, model, req, encode_result, design_out, show_cost, report=None):
        self.model = model
        # req: items, desc, prices, level, effort, length, shape, split, user_dir
        #      (+ 있으면) names, price_rules, expected_sets, brand, repeat_price_for_all,
        #      partial_preview (False = 중간 그림 안 만듦, 기본 True)
        self.req = req
        self.req.setdefault("names", [])
        self.req["user_dir"] = req_user_dir(self.req)
        self.encode_result = encode_result
        self.design_out = design_out
        self.show_cost = show_cost
        # 실험 보고서 (RunReport). 안 넘기면(서빙 API 등) 메모리에만 두고 저장 · 자동 평가(luna 심사 비용)는 안 해요
        self.evaluate = report is not None
        self.report = report if report is not None else RunReport({})
        self.report.saved = self.evaluate         # 엑셀로 남기는 보고서인지 (자동 검수를 할지 정할 때 봐요)
        self.q = queue.Queue()
        self.cancel_event = threading.Event()
        self.totals = {"ok": 0, "failed": 0, "usd": 0.0, "priced": True}
        self.lock = threading.Lock()
        self.tip_cache, self.tip_lock = {}, threading.Lock()
        self.hands_all = list_scenes()
        if not self.hands_all:
            raise UserError(400, "nailhand 폴더에 장면 사진이 없어요", "HAND_NOT_FOUND")
        self.hand_by_id = {h["id"]: h for h in self.hands_all}
        self.progress = Progress(self.put_progress, model.a.settings["request"]["concurrency"])

    # ------------------------------------------------------------------ 공통
    def put(self, kind, obj):
        if self.cancel_event.is_set():
            return
        self.q.put((kind, obj.model_dump()))

    def put_progress(self, percent, stage, text, done, total):
        self.put("progress", S.BannerProgressEvent(percent=percent, stage=stage, text=text, done=done, total=total))

    def check_cancelled(self):
        if self.cancel_event.is_set():
            raise InterruptedError("generation cancelled")

    def add_cost(self, usd):
        with self.lock:
            self.totals["usd"] += _add(usd)
            self.totals["priced"] &= usd is not None

    def get_tips(self, d, tipset):
        """세트의 팁 하나씩 사진 (미리보기와 생성이 같은 결과를 쓰게 한 번만 잘라요). 점수 낮은 팁은 luna 재확인."""
        key = id(tipset)
        with self.tip_lock:
            if key in self.tip_cache:
                return self.tip_cache[key]
        res = tip_crops(d, tipset, verify=getattr(self.model, "verify_tips", None),
                        measure=getattr(self.model, "measure_tips", None))
        with self.tip_lock:
            self.tip_cache[key] = res
        return res

    # ------------------------------------------------------------------ 결과 1장
    def work(self, i, raw, d, tipset):
        run_bind(self.report, i)
        t_item = time.time()
        done_item = lambda st: self.report.item(i, 상태=st, **{"생성 시간(초)": round(time.time() - t_item, 1)})
        try:
            self.check_cancelled()
            img, tip_imgs, info = self.make_item(i, raw, d, tipset)
            done_item("완료")
            self.judge_fingers(i, img, tip_imgs, info)
        except InterruptedError:                 # 취소됨 (서빙 시간 초과 · 가격표 없음 등) - 결과도 오류도 안 보내요
            done_item("취소")
        except UserError as e:
            done_item(f"실패: {e.msg}")
            print(f"배너 {i + 1}번 실패 [{e.code}]: {e.msg}")
            self.fail(i, e.status, e.code, e.msg)
        except Exception as e:
            done_item(f"실패: {type(e).__name__}")
            print(f"배너 {i + 1}번 오류:", repr(e))
            self.fail(i, 500, "INTERNAL_ERROR", f"만드는 중 오류가 났어요: {type(e).__name__}")
        finally:
            self.progress.item_done(i)
            run_unbind()

    def fail(self, i, status, code, msg):
        with self.lock:
            self.totals["failed"] += 1
        self.put("item_error", S.BannerErrorEvent(item=i, status=status, code=code, message=msg))

    def stage(self, i, step, text):
        self.put("item_stage", S.BannerStageEvent(item=i, step=step, text=text))
        self.progress.item_step(i, step)

    def safe_tips(self, d, tipset):
        if not isinstance(tipset, dict):
            return None
        try:
            return self.get_tips(d, tipset)      # 팁 하나씩 (둘레 하얗게)
        except Exception as e:                   # 팁 자르기가 실패해도 세트 사진 통째로 계속 진행
            print(f"  [경고] 팁 자르기 실패 - 세트 사진 그대로 진행: {e!r}")
            return None

    def analyze(self, raw, d, tipset, tip_imgs):
        """디자인 인식 (+ 팁마다 캐릭터 방향 힌트)"""
        d = set_view(d, tipset)                  # 뒤집은 세트도 팁 사진과 같은 모습으로 (거울상 X)
        if tipset and tip_imgs:
            # 장면 추천에서 브라우저가 되돌려 보내는 세트 미리보기와 같은 캐시 키를 써요.
            raw = base64.b64decode(data_url(d, SET_PREVIEW_QUALITY).partition(",")[2])
        ref, an = self.model.analyze_design(raw, d, effort=self.req["effort"], tipset=bool(tipset), tip_images=tip_imgs)
        if an is not None and tip_imgs and isinstance(tipset, dict):
            cd = character_dir_hints(tip_imgs, tipset)
            zs = tip_zone_hints(tip_imgs, tipset)        # 손가락별 무늬 구간 (luna 세트 확인에서 잰 값 - 추가 호출 없음)
            z3 = tip_3d_zones(tip_imgs, tipset)      # 손가락별 입체(캐릭터 · 3D 장식) 구간 - 엄지 ~ 새끼 어디든
            an = dict(an, tip_char_dirs=cd, tip_zones=zs, tip_3d_zones=z3)
            an, notes = reconcile_set_checks(an, tip_imgs, tipset)      # 투명 바탕 · 팁 모양: 두 luna 판단이 다르면 잰 값 쪽으로
            for k_, v_ in notes.items():
                print(f"  [{k_}] {v_}")
            run_note(**notes)
            for k, h_ in enumerate(cd):
                if h_:
                    print(f"  [캐릭터 방향] {FINGER_LABELS_KO[k]}: {h_}")
            hit = raised_fingers(an, range(1, len(tip_imgs) + 1))
            print(f"  [입체 장식] {', '.join(FINGER_LABELS_KO[k - 1] for k in hit) or '없음'}")
            for k, z_ in enumerate(zs):
                if z_:
                    print(f"  [무늬 구간] {FINGER_LABELS_KO[k]}: {z_}")
        return ref, an

    def pick_scene(self, i, an):
        hid = (an or {}).get("suggested_hand")
        auto = hid in self.hand_by_id
        hand = self.hand_by_id[hid] if auto else self.hands_all[i % len(self.hands_all)]
        hand = self.thumb_scene(hand, an)
        self.report.item(i, **{"고른 레퍼런스": hand["id"], "레퍼런스 고른 방법": "luna 자동" if auto else "순서대로(인식 실패)"})
        self.put("item_design", S.BannerDesignEvent(
            item=i, design=self.design_out(an), hand_auto=auto,
            hand=S.Hand(id=hand["id"], label=hand["label"], url=hand["url"]),
            hand_reason_ko=(an or {}).get("hand_reason_ko", "") if auto else ""))
        return hand

    def _thumb_shown(self, scene_id):
        shown = getattr(self.model, "_thumb_shown", None)
        return bool(shown(scene_id)) if shown else True          # 모르면(가짜 모델 등) 바꾸지 않아요

    def thumb_scene(self, hand, an):
        """엄지 팁에 입체 장식(비즈 · 큐빅 · 진주 · 참 · 캐릭터)이 있는데 고른 장면에 엄지가 안 보이면, 같은 분위기 폴더에서
        엄지가 보이는 장면으로 바꿔요 (엄지가 안 보이면 그 장식이 결과 사진에서 빠져요). 같은 분위기에 없으면 그대로
        (분위기를 바꾸는 판단은 luna 가 장면을 고를 때 [thumb visible] 표시를 보고 해요)."""
        if not raised_fingers(an, [1]) or self._thumb_shown(hand["id"]):
            return hand
        same = [h for h in self.hands_all if h.get("category") == hand.get("category") and h["id"] != hand["id"]
                and self._thumb_shown(h["id"])]
        if not same:
            print(f"  (엄지 입체 장식: '{hand.get('category')}' 분위기에 엄지가 보이는 레퍼런스가 없어서 그대로 써요)")
            return hand
        print(f"  (엄지 입체 장식: 엄지가 안 보이는 {hand['id']} 대신 같은 분위기의 {same[0]['id']} 를 써요)")
        return same[0]

    def judge_fingers(self, i, img, tips, info):
        """자동 평가 ③: 결과 사진의 손가락마다 몇 번 팁 디자인인지 -> 전체 정확도.
        자동 검수에서 이미 판정했으면 luna 를 또 부르지 않아요."""
        if not tips:
            return
        ac = info.get("auto_check") or {}
        if ac.get("seen"):
            self.report.add_fingers(i, ac["seen"], len(tips))
            return
        if not self.evaluate or not hasattr(self.model, "judge_fingers"):
            return
        try:
            self.report.add_fingers(i, self.model.judge_fingers(img, tips), len(tips))
        except Exception as e:
            print(f"  ! 손가락 배정 평가 실패: {e!r}")

    def make_item(self, i, raw, d, tipset):
        r = self.req
        self.check_cancelled()
        self.stage(i, "analyzing", "디자인 인식 · 손 고르는 중...")
        tip_imgs = self.safe_tips(d, tipset)
        self.check_cancelled()
        ref, an = self.analyze(raw, d, tipset, tip_imgs)
        self.check_cancelled()                   # 여기서 멈추면 이미지 생성 비용이 안 들어요
        hand = self.pick_scene(i, an)
        handimg = ImageOps.exif_transpose(Image.open(scene_path(hand["id"]))).convert("RGB")
        self.stage(i, "applying", "장면 사진에 네일 입히고 음료 색 · 배경 바꾸는 중...")
        # 중간 그림(미리보기): 화면이 받을 때만. 서빙은 안 써서(partial_preview=False) 스트리밍 자체를 안 해요 (시간 · 출력 토큰 절약)
        on_partial = (lambda im, k: self.put("item_partial", S.BannerPartialEvent(
            item=i, phase="banner", index=k, image=data_url(im, 70, half=True)))) if r.get("partial_preview", True) else None
        img, ms, info = self.model.generate_scene(
            handimg, ref, desc=r["desc"], size=r["level"], scene_id=hand["id"], analysis=an,
            on_partial=on_partial,
            nail_length=r["length"], nail_shape=r["shape"],
            tip_images=tip_imgs, set_image=clean_set_photo(set_view(d, tipset), tipset) if isinstance(tipset, dict) else None,
            set_hide=(lambda hide: clean_set_photo(set_view(d, tipset), tipset, hide)) if isinstance(tipset, dict) else None)
        self.check_cancelled()
        data, mime = self.encode_result(img)
        item_usd = info.get("usd")
        with self.lock:
            self.totals["ok"] += 1
        self.add_cost(item_usd)
        self.put("item_banner", S.BannerResultEvent(
            item=i, image=f"data:{mime};base64," + base64.b64encode(data).decode(), mime=mime,
            width=img.width, height=img.height, ms=int(ms), item_usd=item_usd if self.show_cost else None))
        return img, tip_imgs, info

    # ------------------------------------------------------------------ ⓪ 세트 나누기
    def find_sets(self, n, img, expected_sets=0):
        self.check_cancelled()
        try:
            sets, cost = self.model.split_sheet(img, expected_sets=expected_sets)
            self.check_cancelled()
        except UserError:
            raise
        except Exception as e:
            print("세트 나누기 오류:", repr(e))
            return []
        self.add_cost(cost.get("usd"))
        if sets and self.evaluate and hasattr(self.model, "judge_detection"):   # 자동 평가 ①: 팁 찾기 F1 (luna 심사)
            names = self.req["names"]
            self.report.add_detect(names[n] if n < len(names) else n + 1, self.model.judge_detection(img, sets))
        return sets

    def straighten(self, n, raw, full, sets, turn, expected_sets=0):
        """① 올린 원본을 통째로 돌려 Y축을 위아래로 똑바로 ② 돌린 사진에서 세트를 다시 찾아요 -> (사진, 세트)"""
        force = bool(self.req["user_dir"])
        try:
            full_up = rotate_keep(open_upload(raw, 2560), turn)[0]
            full_up.thumbnail((1536, 1536))
            print(f"  [회전 보정] {n + 1}번 사진을 {turn:.1f}도 돌렸어요 -> 돌린 사진에서 세트를 다시 찾아요")
            sets2, cost2 = self.model.split_sheet(full_up, expected_sets=expected_sets,
                                                  **known_sets_kw(self.model, len(sets)))
            self.check_cancelled()
            self.add_cost(cost2.get("usd"))
            if sets2:
                return full_up, sets2
        except UserError:
            raise
        except Exception as e:
            print(f"  ! 회전 보정 후 세트 찾기 실패 - 처음 찾은 위치를 옮겨 써요: {e!r}")
        full_up, sets_up, _ = straighten_sheet(full, sets, force=force)    # 다시 못 찾으면 처음 위치를 옮겨 써요
        return full_up, sets_up

    def add_price_sheet(self, n, raw, turn, priced, found, layout_sets=None):
        """원본 사진(큰 크기)에 매장 이름 + 세트마다 가격 배지. layout_sets = 이 사진의 모든 세트 (배지 자리 계산용)"""
        try:
            big = open_upload(raw, 2560)
            if turn:                             # 세트 위치가 회전 보정한 사진 기준이에요
                big, _ = rotate_keep(big, turn)
            ps = price_sheet(big, priced, self.req.get("brand", ""), layout_sets=layout_sets)
            self.put("price_sheet", S.BannerPriceSheetEvent(source=n, image=data_url(ps, 92),
                                                            prices=[p for _, p in priced], sets=found))
            print(f"  가격표: {n + 1}번 사진 {len(priced)}세트 ({', '.join(p for _, p in priced)})")
        except Exception as e:
            print("  ! 가격표 만들기 실패:", repr(e))

    def hi_source(self, raw, turn):
        """고해상도 원본 (회전 보정 포함) - 직선으로 잘린 팁을 여기서 다시 잘라요"""
        if not TIP_HI_RECUT:
            return None
        try:
            hi_src = open_upload(raw, 2560)
            return rotate_keep(hi_src, turn)[0] if turn else hi_src
        except Exception as e:
            print(f"  ! 고해상도 원본 준비 실패: {e!r}")
            return None

    def turned_sets(self, n, raw, full, sets, expected=0):
        """회전 보정 -> (돌린 사진에서 찾은 세트, 돌린 사진, 고해상도 원본, 각도)"""
        turn = sheet_turn(full, sets, force=bool(self.req["user_dir"])) if sets else 0.0
        full_up, sets_up = self.straighten(n, raw, full, sets, turn, expected) if turn else (full, sets)
        hi_src = self.hi_source(raw, turn) if sets else None
        return sets_up, full_up, hi_src, turn

    def usable_sets(self, full_up, sets_up):
        """읽는 순서(위 줄부터, 같은 줄은 왼쪽부터)로 잘라낸 세트 -> [(세트, 잘라낸 사진)]. 가장자리에서 잘린 세트는 빼요."""
        skip_incomplete = self.model.a.settings["sheet"]["skip_incomplete"]
        out = []
        for st in sets_reading_order(sets_up):
            self.check_cancelled()
            others = neighbor_rows(sets_up, st)          # 다른 세트 줄 쪽은 하얗게 (위 · 아래 줄 팁이 끼지 않게)
            crop = set_crop(full_up, st, others) if st.get("complete", True) or not skip_incomplete else None
            if crop is not None:
                crop.info["neighbor_rows"] = others      # 고해상도 세트 사진도 똑같이 잘라요
                out.append((st, crop))
        return out

    @staticmethod
    def check_set_count(expected, found):
        """프롬프트에 적은 세트 수와 다르면 멈춰요 (가격이 엉뚱한 세트에 붙지 않게)"""
        if expected and found != expected:
            raise UserError(422, f"세트를 {found}개로 인식했지만 프롬프트에 적은 세트 수는 {expected}개예요. "
                            "가격을 잘못 배정하지 않도록 생성을 멈췄습니다. 세트 수를 확인해 다시 시도해 주세요.",
                            "INVALID_REQUEST")

    def base_prices(self, n_sets, prices):
        """순서대로 적은 가격을 세트 수만큼 꺼내요 ('모든 세트 같은 가격'이면 첫 가격을 모두에)"""
        if self.req.get("repeat_price_for_all") and prices:
            return [prices[0]] * n_sets
        return [prices.pop(0) if prices else None for _ in range(n_sets)]

    def set_items(self, n, pairs, set_prices, hi_src, turn=0.0):
        """[(세트, 잘라낸 사진)] + 세트마다 가격 -> 만들 사진 목록, 설명, 가격 붙은 세트"""
        out, info, priced = [], [], []
        for (st, crop), price in zip(pairs, set_prices):
            if price:
                priced.append((st, price))           # 가격 라벨은 회전 보정한 사진 위에
            cr = crop.copy()
            cr.thumbnail((self.model.a.ref_size, self.model.a.ref_size))
            hints = set_hints(crop, cr, st, hi_src, self.req["user_dir"])
            hints["luna_coords"] = luna_coords(st, turn)       # 실험 기록용 (팁 자르기에는 안 써요)
            out.append((png_of(cr), cr, hints))
            info.append((n, f"{n + 1}번 사진 · {len(out)}세트" + (f" · 가격 {price}" if price else "")
                         + (f" · {st['summary_ko']}" if st.get("summary_ko") else "")))
        return out, info, priced

    def split_photo(self, n, raw, d, prices):
        """사진 1장 -> [(png, 세트 사진, hints)], [(n, 설명)]. prices 는 앞에서부터 꺼내 써요."""
        self.check_cancelled()
        full = open_upload(raw, 1536)
        expected = self.req.get("expected_sets", 0) if len(self.req["items"]) == 1 else 0
        sets = self.find_sets(n, full, expected)
        sets_up, full_up, hi_src, turn = self.turned_sets(n, raw, full, sets, expected)
        self.check_set_count(expected, len(sets_up))
        pairs = self.usable_sets(full_up, sets_up)
        layout = [st for st, _ in pairs]        # 위치 규칙(왼쪽 · 오른쪽 · 행 · 열 · 세트 번호)으로 세트마다 가격
        _, set_prices = assign_set_prices(layout, self.base_prices(len(pairs), prices), self.req.get("price_rules"))
        out, info, priced = self.set_items(n, pairs, set_prices, hi_src, turn)
        if priced:
            self.add_price_sheet(n, raw, turn, priced, len(out), layout_sets=layout)
        if not out:       # 세트 사진이 아니면 사진 전체를 1개로
            out.append((raw, d, False))
            info.append((n, f"{n + 1}번 사진 (세트를 찾지 못해 사진 전체)"))
        return out, info

    def split_all(self):
        """사진마다 세트를 찾아 세트 하나 = 만들 사진 하나로 펼쳐요 -> ([(raw, 잘라낸 사진, tipset)], 설명, 뺀 수)"""
        prices = list(self.req["prices"])
        out, info = [], []
        for n, (raw, d) in enumerate(self.req["items"]):
            self.check_cancelled()
            o, i = self.split_photo(n, raw, d, prices)
            out += o
            info += i
        if prices and not self.req.get("repeat_price_for_all"):
            print(f"  ! 가격 {len(self.req['prices'])}개 중 {len(prices)}개는 붙일 세트가 없어서 뺐어요")
        max_sets = self.model.a.settings["sheet"]["max_sets"]
        dropped = max(0, len(out) - max_sets)
        out, info = out[:max_sets], info[:max_sets]
        if (SET_UPRIGHT or self.req["user_dir"]) and any(isinstance(w[2], dict) for w in out):
            self.orient_sets(out, info)
        return out, info, dropped

    # ------------------------------------------------------------------ 세트마다 손톱 끝 위/아래
    def check_user_dir(self, n, out, info, datas, user_dir):
        """정한 방향(user_dir)과 luna 세트 확인이 거의 모두 반대면 이미지 생성 전에 멈춰요 (USER_DIR_CHECK).
        luna 세트 확인 결과만 세요 (이미 받은 답이라 추가 호출 · 비용 없음). 확인 결과가 없으면 그대로 진행."""
        if not USER_DIR_CHECK:
            return
        up_v = dn_v = 0
        for k, w in enumerate(out):
            if info[k][0] == n and isinstance(w[2], dict) and datas[k]:
                u, d_ = set_tip_votes(w[2], datas[k])
                up_v += u
                dn_v += d_
        against = up_v if user_dir == "down" else dn_v
        if not against or against < USER_DIR_CHECK * (up_v + dn_v):
            return
        want, other = ("아래", "위") if user_dir == "down" else ("위", "아래")
        print(f"  [손톱 끝 방향] {n + 1}번 사진: {want}로 정했지만 luna 는 {other} {against}표 / {up_v + dn_v}표 -> 멈춰요")
        # 세트 나누기 단계라 세트 칸(run_note)이 아직 없어요 -> 실험 요약에 남겨요 (엑셀 요약 시트. Langfuse 는 숫자만이라 안 가요)
        self.report.meta["중단 사유"] = f"손톱 끝 방향: 정한 방향 {want}, luna {other} {against}/{up_v + dn_v}표"
        raise UserError(422, f"사진 속 팁의 손톱 끝이 {other}쪽으로 놓여 있어요. 모든 팁을 손톱 끝이 {want}로 오게 놓고 "
                        "다시 찍어 올려 주세요.", "INVALID_IMAGE")

    def photo_up(self, out, info, datas):
        """손톱 끝 위/아래는 업로드 사진 1장마다 한 번만 정해요 -> {사진 번호: 위인지}
        같은 사진의 세트는 모두 똑같이 (아래면 전부 상하 거울 뒤집기). 세트마다 따로 뒤집지 않아요"""
        user_dir = self.req["user_dir"]
        result = {}
        for n in {src for src, _ in info}:
            if user_dir:       # 사용자가 정했어요: 위 = 그대로, 아래 = 세트마다 상하 거울 뒤집기 (luna 판단은 확인에만 써요)
                self.check_user_dir(n, out, info, datas, user_dir)
                result[n] = user_dir == "up"
                print(f"  [손톱 끝 방향] {n + 1}번 사진: 사용자 지정 {TIP_DIR_KO[user_dir]} -> "
                      + ("그대로" if result[n] else "모든 세트를 상하 거울 뒤집기")
                      + " -> 왼쪽부터 엄지 · 검지 · 중지 · 약지 · 새끼 (캐릭터 · 디자인 방향도 이 방향 그대로)")
                continue
            up_v = dn_v = 0
            for k, w in enumerate(out):
                if info[k][0] == n and isinstance(w[2], dict):
                    u, d_ = set_tip_votes(w[2], datas[k])
                    up_v += u
                    dn_v += d_
            result[n] = up_v >= dn_v
            print(f"  [손톱 끝 방향] {n + 1}번 사진: 위 {up_v}표 / 아래 {dn_v}표 -> "
                  + ("그대로" if result[n] else "모든 세트를 똑같이 상하 거울 뒤집기"))
        return result

    def orient_one(self, k, w, data, up):
        try:
            cr2, h2 = orient_set(w[1], w[2], data, up)
        except Exception as e:
            print(f"  ! 세트 세우기 실패 - 그대로: {e!r}")
            return w
        if data and data.get("tips"):        # luna 팁 행 위아래를 사진에서 재서 확인 (틀리면 행 전체가 밀려요)
            try:
                before = h2
                h2, note = check_row(cr2, h2)
                self.report.item(k, **{ROW_KEY: row_coords(cr2, before, h2)})
            except Exception as e:
                note = f"확인 실패 - luna 그대로 ({type(e).__name__})"
            if note:
                print(f"  [팁 행 위아래] {k + 1}번 세트: {note}")
                self.report.item(k, **{"팁 행 위아래(사진에서 확인)": note})
        if data:
            print(f"  [세트 확인] {k + 1}번 세트: {h2.get('shape')} / {h2.get('length')}"
                  + (f" (표본 {h2.get('ref_pick')}번 {h2['ref_name']} · 팁 자르기는 luna 가 본 "
                     f"{h2.get('luna_shape')} / {h2.get('luna_length')})" if h2.get("ref_name") else "")
                  + f" · 팁 {len(data['tips'])}개 · 기준 {int(data.get('reference') or 0)}번"
                  + ("" if self.req["user_dir"] else f"  (luna 가 본 손톱 끝: {'위' if data.get('free_edge_at_top') else '아래'}"
                                                     f" - {data.get('note_ko', '')})"))
        if h2.get("set_flipped"):                # 모델에 보여 줄 세트 사진은 팁마다 좌우도 되돌려요 (팁 사진과 같은 모습)
            try:
                h2["set_view"] = unmirror_set_photo(cr2, h2)
            except Exception as e:
                print(f"  ! 세트 사진 좌우 되돌리기 실패 - 뒤집은 사진 그대로: {e!r}")
        return (w[0] if cr2 is w[1] else png_of(cr2)), cr2, h2

    def orient_sets(self, out, info):
        """세트마다 luna 가 세트 전체를 보고 손톱 끝 위/아래 · 모양 · 크기 확인 -> 아래면 상하 뒤집기 (out 을 바로 고쳐요)"""
        self.put("sets_stage", S.BannerStageEvent(item=0, step="analyzing", text="세트마다 손톱 끝 방향 · 모양 확인 중..."))
        self.progress.phase("splitting", 6, "세트마다 손톱 끝 방향 · 모양 확인 중")
        insp = getattr(self.model, "inspect_set", None)

        def inspect_one(k, w):
            if not isinstance(w[2], dict):
                return None
            run_bind(self.report, k)                         # 작업 스레드도 보고서에 묶어야 '세트 확인' 단계가 남아요
            try:
                return inspect_set_safe(w[1], insp)
            finally:
                run_unbind()
        with ThreadPoolExecutor(max_workers=4) as ex:      # ① 세트마다 luna 확인 (아직 뒤집지 않아요)
            datas = list(ex.map(inspect_one, range(len(out)), out))
        up = self.photo_up(out, info, datas)               # ② 사진마다 위/아래
        for k, w in enumerate(out):                        # ③ 사진 방향대로 세트마다 같은 처리
            if isinstance(w[2], dict):
                out[k] = self.orient_one(k, w, datas[k], up[info[k][0]])

    # ------------------------------------------------------------------ 전체 흐름
    def chart_url(self, w):
        if not isinstance(w[2], dict):
            return None
        try:
            ch = tip_chart(self.get_tips(w[1], w[2]), korean=True, height=200)
        except Exception as e:
            print(f"  [경고] 팁 미리보기 실패: {e!r}")
            return None
        return data_url(ch, 88) if ch else None

    def _prepare_one(self, i, w):
        run_bind(self.report, i)
        t1 = time.time()
        try:
            tl = self.get_tips(w[1], w[2])
            if tl and self.evaluate and hasattr(self.model, "judge_crops"):   # 자동 평가 ②: 팁 오리기 IoU (luna 심사)
                self.report.add_crops(i, self.model.judge_crops(tl))
        except Exception as e:
            print(f"  [경고] 팁 자르기 · 평가 실패: {e!r}")
        finally:
            self.report.item(i, **{"팁 나누기 · 확인 시간(초)": round(time.time() - t1, 1)})
            run_unbind()

    def prepare_tips(self, work_items):
        """세트마다 팁 자르기 (luna 재확인 포함) - 동시에"""
        sets = [(i, w) for i, w in enumerate(work_items) if isinstance(w[2], dict)]
        if not sets:
            return
        self.put("sets_stage", S.BannerStageEvent(item=0, step="analyzing", text="팁 나누고 확인하는 중..."))
        self.progress.phase("tips", 10, "팁 나누고 확인하는 중")
        with ThreadPoolExecutor(max_workers=4) as ex:
            list(ex.map(lambda iw: self._prepare_one(*iw), sets))

    def record_luna_coords(self, i, hints):
        """luna 가 답한 팁 좌표를 실험 기록에 (세트 사진이 아니면 없음)"""
        if isinstance(hints, dict) and hints.get("luna_coords"):
            self.report.item(i, **{LUNA_KEY: hints["luna_coords"]})

    def split_items(self):
        """세트 나누기 -> 만들 목록. 실패하면 오류 이벤트를 보내고 None"""
        self.put("sets_stage", S.BannerStageEvent(item=0, step="analyzing", text="세트 나누는 중..."))
        self.progress.phase("splitting", 2, "사진에서 팁 세트 나누는 중")
        try:
            work_items, info, dropped = self.split_all()
        except UserError as e:
            self.report.meta.setdefault("중단 사유", e.msg)      # 엑셀 요약용 (Langfuse 는 고정 문구 ERROR 만)
            self.put("item_error", S.BannerErrorEvent(item=0, status=e.status, code=e.code, message=e.msg))
            self.put("done", S.BannerDoneEvent(total=0, ok=0, failed=1, usd=None, krw=None, today=None))
            return None
        self.prepare_tips(work_items)
        names = self.req["names"]
        for i, (n, lab) in enumerate(info):
            self.report.item(i, **{"원본 사진": names[n] if n < len(names) else n + 1, "세트 설명": lab})
            self.record_luna_coords(i, work_items[i][2])
        self.put("sets", S.BannerSetsEvent(total=len(work_items), dropped=dropped, items=[
            S.BannerSetItem(item=i, source=n, label=lab, thumb=data_url(set_view(w[1], w[2]), SET_PREVIEW_QUALITY),
                            is_set=bool(w[2]),
                            tips_chart=self.chart_url(w),
                            tip_images=[saved_tip_url(im) for im in (self.safe_tips(w[1], w[2]) or [])])
            for i, ((n, lab), w) in enumerate(zip(info, work_items))]))
        return work_items

    def done_event(self, total):
        cost = self.model.cost
        today = cost.summary()["today"] if (self.show_cost and cost) else None
        usd = self.totals["usd"] if (self.show_cost and self.totals["priced"]) else None
        krw = usd * cost.krw if (usd is not None and cost and cost.krw) else None
        self.progress.finish(self.totals["ok"], total)
        self.put("done", S.BannerDoneEvent(total=total, ok=self.totals["ok"], failed=self.totals["failed"],
                                           usd=usd, krw=krw, today=today))

    def work_list(self):
        """만들 사진 목록 [(raw, 사진, tipset)]. 세트 나누기에서 멈췄으면 None."""
        if not self.req["split"]:
            for i, name in enumerate(self.req["names"]):
                self.report.item(i, **{"원본 사진": name})
            return [(raw, d, False) for raw, d in self.req["items"]]
        return self.split_items()

    def run_all(self):
        """생성 요청 1번. 서빙 API 도 이걸 바로 불러요.
        끝나면(취소 · 오류 포함) Langfuse 로 실행 숫자를 보내요 (키가 있을 때만, 엑셀 저장과 따로)."""
        run_bind(self.report)                 # 세트 나누기 등 '전체' 단계도 보고서에
        try:
            self._run_all()
        finally:
            run_unbind()
            self.report.share()

    def _run_all(self):
        if self.cancel_event.is_set():
            return
        work_items = self.work_list()
        if work_items is None or self.cancel_event.is_set():
            return
        n_items = len(self.req["items"])
        print(f"\n배너 요청: {len(work_items)}장" + (f" (사진 {n_items}장에서 세트 나눔)" if self.req["split"] else ""))
        self.run_items(work_items)
        if not self.cancel_event.is_set():
            self.done_event(len(work_items))

    def run_items(self, work_items):
        """결과마다 동시에 만들어요. 그동안 몇 초마다 진행률을 다시 계산해요."""
        self.progress.start_items(len(work_items))
        stop_tick = threading.Event()
        threading.Thread(target=self.tick_progress, args=(stop_tick,), daemon=True).start()
        threads = []
        for i, (raw, d, tip) in enumerate(work_items):
            if self.cancel_event.is_set():      # 취소되면 더 시작하지 않아요
                break
            t = threading.Thread(target=self.work, args=(i, raw, d, tip), daemon=True)
            t.start()
            threads.append(t)
        for t in threads:
            t.join()
        stop_tick.set()

    def tick_progress(self, stop):
        while not stop.wait(PROGRESS_TICK_SECONDS):
            self.progress.tick()

    def run_all_report(self):
        try:
            self.run_all()
        finally:
            self.q.put(None)
            self.report.save()                # outputs/nailshot/reports/실험보고서_<시각>.xlsx + 누적

    def start(self):
        threading.Thread(target=self.run_all_report, daemon=True).start()

    def events(self, request=None):
        """SSE 이벤트. request 는 예전 호출 형식(job.events(request))과 맞추려고 받기만 해요"""
        yield ": start\n\n"
        while True:
            try:
                item = self.q.get(timeout=15)
            except queue.Empty:
                yield ": keep-alive\n\n"          # 연결이 끊기지 않게
                continue
            if item is None:
                break
            kind, payload = item
            yield f"event: {kind}\ndata: {json.dumps(payload, ensure_ascii=False, default=str)}\n\n"
