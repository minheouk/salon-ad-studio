"""배너 화면(POST /api/banner_stream) 한 번의 요청을 처리해요.

  ⓪ (세트 나누기) 사진마다 팁 세트를 찾아 세트 하나 = 결과 1장으로 펼쳐요
  ① 인식 모델이 디자인 인식 + 장면 사진(nailhand) 고르기
  ② 이미지 모델이 그 장면 사진의 손톱 · 음료 색 · 배경을 바꿔요 (= 완성품)
진행 상황은 SSE 이벤트로 바로바로 보내요.
"""
import asyncio
import base64
import io
import json
import queue
import threading
from concurrent.futures import ThreadPoolExecutor

from PIL import Image, ImageOps

import api_schema as S
from nailshot.config import TIP_DIR_KO, UserError
from nailshot.scenes import list_scenes, scene_path
from nailshot.price_sheet import assign_set_prices, price_sheet
from nailshot.sheet import (hi_set, inspect_set_safe, orient_set, rotate_keep, set_crop, set_tip_votes,
                            sets_reading_order, sheet_turn, straighten_sheet)
from nailshot.tip_chart import tip_chart
from nailshot.tip_crop import tip_crops


def data_url(img, quality=90, half=False):
    if half:
        img = img.resize((max(1, img.width // 2), max(1, img.height // 2)))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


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
    hints.update(hi_set(hi_src, st, cr))
    return hints


def png_of(img):
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


class BannerJob:
    """요청 하나. start() 로 뒤에서 돌리고 events() 로 SSE 를 내보내요."""

    def __init__(self, model, req, encode_result, design_out, show_cost):
        self.model = model
        self.req = req                      # dict: items, names, desc, prices, level, effort, length, shape, split, user_dir
        self.encode_result = encode_result
        self.design_out = design_out
        self.show_cost = show_cost
        self.q = queue.Queue()
        self.cancel_event = threading.Event()
        self.totals = {"ok": 0, "failed": 0, "usd": 0.0, "priced": True}
        self.lock = threading.Lock()
        self.tip_cache, self.tip_lock = {}, threading.Lock()
        self.hands_all = list_scenes()
        if not self.hands_all:
            raise UserError(400, "nailhand 폴더에 장면 사진이 없어요", "HAND_NOT_FOUND")
        self.hand_by_id = {h["id"]: h for h in self.hands_all}

    # ------------------------------------------------------------------ 공통
    def put(self, kind, obj):
        if self.cancel_event.is_set():
            return
        self.q.put((kind, obj.model_dump()))

    def check_cancelled(self):
        if self.cancel_event.is_set():
            raise InterruptedError("generation cancelled")

    def add_cost(self, usd):
        with self.lock:
            self.totals["usd"] += 0.0 if usd is None else float(usd)
            self.totals["priced"] &= usd is not None

    def get_tips(self, d, tipset):
        """세트의 팁 하나씩 사진 (미리보기와 생성이 같은 결과를 쓰게 한 번만 잘라요). 점수 낮은 팁은 luna 재확인."""
        key = id(tipset)
        with self.tip_lock:
            if key in self.tip_cache:
                return self.tip_cache[key]
        res = tip_crops(d, tipset, verify=getattr(self.model, "verify_tips", None))
        with self.tip_lock:
            self.tip_cache[key] = res
        return res

    # ------------------------------------------------------------------ 결과 1장
    def work(self, i, raw, d, tipset):
        try:
            self.check_cancelled()
            self.make_item(i, raw, d, tipset)
        except InterruptedError:
            return
        except UserError as e:
            print(f"배너 {i + 1}번 실패 [{e.code}]: {e.msg}")
            self.fail(i, e.status, e.code, e.msg)
        except Exception as e:
            print(f"배너 {i + 1}번 오류:", repr(e))
            self.fail(i, 500, "INTERNAL_ERROR", f"만드는 중 오류가 났어요: {type(e).__name__}")

    def fail(self, i, status, code, msg):
        with self.lock:
            self.totals["failed"] += 1
        self.put("item_error", S.BannerErrorEvent(item=i, status=status, code=code, message=msg))

    def stage(self, i, step, text):
        self.put("item_stage", S.BannerStageEvent(item=i, step=step, text=text))

    def safe_tips(self, d, tipset):
        if not isinstance(tipset, dict):
            return None
        try:
            return self.get_tips(d, tipset)      # 팁 하나씩 (둘레 하얗게)
        except Exception as e:                   # 팁 자르기가 실패해도 세트 사진 통째로 계속 진행
            print(f"  [경고] 팁 자르기 실패 - 세트 사진 그대로 진행: {e!r}")
            return None

    def pick_scene(self, i, an):
        hid = (an or {}).get("suggested_hand")
        auto = hid in self.hand_by_id
        hand = self.hand_by_id[hid] if auto else self.hands_all[i % len(self.hands_all)]
        self.put("item_design", S.BannerDesignEvent(
            item=i, design=self.design_out(an), hand_auto=auto,
            hand=S.Hand(id=hand["id"], label=hand["label"], url=hand["url"]),
            hand_reason_ko=(an or {}).get("hand_reason_ko", "") if auto else ""))
        return hand

    def make_item(self, i, raw, d, tipset):
        r = self.req
        self.check_cancelled()
        self.stage(i, "analyzing", "디자인 인식 · 손 고르는 중...")
        tip_imgs = self.safe_tips(d, tipset)
        self.check_cancelled()
        ref, an = self.model.analyze_design(raw, d, effort=r["effort"], tipset=bool(tipset),
                                            tip_images=tip_imgs)
        self.check_cancelled()
        hand = self.pick_scene(i, an)
        handimg = ImageOps.exif_transpose(Image.open(scene_path(hand["id"]))).convert("RGB")
        self.stage(i, "applying", "장면 사진에 네일 입히고 음료 색 · 배경 바꾸는 중...")
        img, ms, info = self.model.generate_scene(
            handimg, ref, desc=r["desc"], size=r["level"], scene_id=hand["id"], analysis=an,
            on_partial=lambda im, k: self.put("item_partial", S.BannerPartialEvent(
                item=i, phase="banner", index=k, image=data_url(im, 70, half=True))),
            nail_length=r["length"], nail_shape=r["shape"],
            tip_images=tip_imgs, set_image=d if isinstance(tipset, dict) else None)
        self.check_cancelled()
        data, mime = self.encode_result(img)
        item_usd = info.get("usd")
        with self.lock:
            self.totals["ok"] += 1
        self.add_cost(item_usd)
        self.put("item_banner", S.BannerResultEvent(
            item=i, image=f"data:{mime};base64," + base64.b64encode(data).decode(), mime=mime,
            width=img.width, height=img.height, ms=int(ms), item_usd=item_usd if self.show_cost else None))

    # ------------------------------------------------------------------ ⓪ 세트 나누기
    def find_sets(self, img, expected_sets=0):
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
        return sets

    def straighten(self, n, raw, full, sets, turn, expected_sets=0):
        """① 올린 원본을 통째로 돌려 Y축을 위아래로 똑바로 ② 돌린 사진에서 세트를 다시 찾아요 -> (사진, 세트)"""
        try:
            full_up = rotate_keep(open_upload(raw, 2560), turn)[0]
            full_up.thumbnail((1536, 1536))
            print(f"  [회전 보정] {n + 1}번 사진을 {turn:.1f}도 돌렸어요 -> 돌린 사진에서 세트를 다시 찾아요")
            sets2, cost2 = self.model.split_sheet(full_up, expected_sets=expected_sets)
            self.check_cancelled()
            self.add_cost(cost2.get("usd"))
            if sets2:
                return full_up, sets2
        except UserError:
            raise
        except Exception as e:
            print(f"  ! 회전 보정 후 세트 찾기 실패 - 처음 찾은 위치를 옮겨 써요: {e!r}")
        full_up, sets_up, _ = straighten_sheet(full, sets)    # 다시 못 찾으면 처음 위치를 옮겨 써요
        return full_up, sets_up

    def add_price_sheet(self, n, raw, turn, priced, found, layout_sets=None):
        """원본 사진(큰 크기)에 세트마다 가격 라벨"""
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

    def turned_sets(self, n, raw, full, sets, expected=0):
        """회전 보정 -> (돌린 사진에서 찾은 세트, 돌린 사진, 고해상도 원본, 각도)"""
        turn = sheet_turn(full, sets) if sets else 0.0
        full_up, sets_up = (self.straighten(n, raw, full, sets, turn, expected) if turn else (full, sets))
        hi_src = None                       # 고해상도 원본 (회전 보정 포함) - 직선으로 잘린 팁을 여기서 다시 잘라요
        if sets:
            hi_src = open_upload(raw, 2560)
            if turn:
                hi_src, _ = rotate_keep(hi_src, turn)
        return sets_up, full_up, hi_src, turn

    @staticmethod
    def check_set_count(expected, found):
        """프롬프트에 적은 세트 수와 다르면 멈춰요 (가격이 엉뚱한 세트에 붙지 않게)"""
        if expected and found != expected:
            raise UserError(422, f"세트를 {found}개로 인식했지만 프롬프트에 적은 세트 수는 {expected}개예요. "
                            "가격을 잘못 배정하지 않도록 생성을 멈췄습니다. 세트 수를 확인해 다시 시도해 주세요.",
                            "INVALID_REQUEST")

    def usable_sets(self, full_up, sets_up):
        """읽는 순서(위 줄부터, 같은 줄은 왼쪽부터)로 잘라낸 세트 -> [(세트, 잘라낸 사진)]. 가장자리에서 잘린 세트는 빼요."""
        skip_incomplete = self.model.a.settings["sheet"]["skip_incomplete"]
        out = []
        for st in sets_reading_order(sets_up):
            self.check_cancelled()
            crop = set_crop(full_up, st) if st.get("complete", True) or not skip_incomplete else None
            if crop is not None:
                out.append((st, crop))
        return out

    def base_prices(self, n_sets, prices):
        """순서대로 적은 가격을 세트 수만큼 꺼내요 ('모든 세트 같은 가격'이면 첫 가격을 모두에)"""
        if self.req.get("repeat_price_for_all") and prices:
            return [prices[0]] * n_sets
        return [prices.pop(0) if prices else None for _ in range(n_sets)]

    def set_items(self, n, pairs, set_prices, hi_src):
        """[(세트, 잘라낸 사진)] + 가격 -> 만들 사진 목록, 설명, 가격 붙은 세트"""
        out, info, priced = [], [], []
        for (st, crop), price in zip(pairs, set_prices):
            if price:
                priced.append((st, price))
            cr = crop.copy()
            cr.thumbnail((self.model.a.ref_size, self.model.a.ref_size))
            out.append((png_of(cr), cr, set_hints(crop, cr, st, hi_src, self.req["user_dir"])))
            info.append((n, f"{n + 1}번 사진 · {len(out)}세트" + (f" · 가격 {price}" if price else "")
                         + (f" · {st['summary_ko']}" if st.get("summary_ko") else "")))
        return out, info, priced

    def split_photo(self, n, raw, d, prices):
        """사진 1장 -> [(png, 세트 사진, hints)], [(n, 설명)]. prices 는 앞에서부터 꺼내 써요."""
        self.check_cancelled()
        full = open_upload(raw, 1536)
        expected = self.req.get("expected_sets", 0) if len(self.req["items"]) == 1 else 0
        sets = self.find_sets(full, expected)
        self.check_cancelled()
        sets_up, full_up, hi_src, turn = self.turned_sets(n, raw, full, sets, expected)
        self.check_set_count(expected, len(sets_up))
        pairs = self.usable_sets(full_up, sets_up)
        layout = [st for st, _ in pairs]
        _, set_prices = assign_set_prices(layout, self.base_prices(len(pairs), prices), self.req.get("price_rules"))
        out, info, priced = self.set_items(n, pairs, set_prices, hi_src)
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
        if any(isinstance(w[2], dict) for w in out):
            self.orient_sets(out, info)
        return out, info, dropped

    # ------------------------------------------------------------------ 세트마다 손톱 끝 위/아래
    def photo_up(self, out, info, datas):
        """손톱 끝 위/아래는 업로드 사진 1장마다 한 번만 정해요 -> {사진 번호: 위인지}"""
        user_dir = self.req["user_dir"]
        result = {}
        for n in {src for src, _ in info}:
            up_v = dn_v = 0
            for k, w in enumerate(out):
                if info[k][0] == n and isinstance(w[2], dict):
                    u, d_ = set_tip_votes(w[2], datas[k])
                    up_v += u
                    dn_v += d_
            if user_dir:       # 사용자가 정했어요: 위 = 그대로, 아래 = 세트마다 상하 거울 뒤집기 (luna 표는 안 써요)
                result[n] = user_dir == "up"
                print(f"  [손톱 끝 방향] {n + 1}번 사진: 사용자 지정 {TIP_DIR_KO[user_dir]} -> "
                      + ("그대로" if result[n] else "모든 세트를 상하 거울 뒤집기")
                      + f" -> 왼쪽부터 엄지 · 검지 · 중지 · 약지 · 새끼 (luna 표 위 {up_v} / 아래 {dn_v} 는 안 써요)")
                continue
            result[n] = up_v >= dn_v
            print(f"  [손톱 끝 방향] {n + 1}번 사진: 위 {up_v}표 / 아래 {dn_v}표 -> "
                  + ("그대로" if result[n] else "모든 세트를 똑같이 상하 거울 뒤집기"))
        return result

    @staticmethod
    def orient_one(k, w, data, up):
        try:
            cr2, h2 = orient_set(w[1], w[2], data, up)
        except Exception as e:
            print(f"  ! 세트 세우기 실패 - 그대로: {e!r}")
            return w
        if data:
            print(f"  [세트 확인] {k + 1}번 세트: {h2.get('shape')} / {h2.get('length')} · 팁 {len(data['tips'])}개 · "
                  f"기준 {int(data.get('reference') or 0)}번  (luna 가 본 손톱 끝: "
                  f"{'위' if data.get('free_edge_at_top') else '아래'} - {data.get('note_ko', '')})")
        return (w[0] if cr2 is w[1] else png_of(cr2)), cr2, h2

    def orient_sets(self, out, info):
        """세트마다 luna 가 손톱 끝 위/아래 · 모양 · 크기 확인 -> 아래면 상하 뒤집기 (out 을 바로 고쳐요)"""
        self.put("sets_stage", S.BannerStageEvent(item=0, step="analyzing", text="세트마다 손톱 끝 방향 · 모양 확인 중..."))
        insp = getattr(self.model, "inspect_set", None)
        with ThreadPoolExecutor(max_workers=4) as ex:
            datas = list(ex.map(lambda w: inspect_set_safe(w[1], insp) if isinstance(w[2], dict) else None, out))
        up = self.photo_up(out, info, datas)
        for k, w in enumerate(out):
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

    def prepare_tips(self, work_items):
        """세트마다 팁 자르기 (luna 재확인 포함) - 동시에"""
        def one(w):
            try:
                self.get_tips(w[1], w[2])
            except Exception as e:
                print(f"  [경고] 팁 자르기 실패: {e!r}")
        sets = [w for w in work_items if isinstance(w[2], dict)]
        if not sets:
            return
        self.put("sets_stage", S.BannerStageEvent(item=0, step="analyzing", text="팁 나누고 확인하는 중..."))
        with ThreadPoolExecutor(max_workers=4) as ex:
            list(ex.map(one, sets))

    def split_items(self):
        """세트 나누기 -> 만들 목록. 실패하면 오류 이벤트를 보내고 None"""
        self.put("sets_stage", S.BannerStageEvent(item=0, step="analyzing", text="세트 나누는 중..."))
        try:
            work_items, info, dropped = self.split_all()
        except InterruptedError:
            self.q.put(None)
            return None
        except UserError as e:
            self.put("item_error", S.BannerErrorEvent(item=0, status=e.status, code=e.code, message=e.msg))
            self.put("done", S.BannerDoneEvent(total=0, ok=0, failed=1, usd=None, krw=None, today=None))
            return None
        self.prepare_tips(work_items)
        self.put("sets", S.BannerSetsEvent(total=len(work_items), dropped=dropped, items=[
            S.BannerSetItem(item=i, source=n, label=lab, thumb=data_url(w[1], 92), is_set=bool(w[2]),
                            tips_chart=self.chart_url(w),
                            tip_images=[data_url(tip, 92) for tip in self.get_tips(w[1], w[2])]
                            if isinstance(w[2], dict) else [])
            for i, ((n, lab), w) in enumerate(zip(info, work_items))]))
        return work_items

    def done_event(self, total):
        cost = self.model.cost
        today = cost.summary()["today"] if (self.show_cost and cost) else None
        usd = self.totals["usd"] if (self.show_cost and self.totals["priced"]) else None
        krw = usd * cost.krw if (usd is not None and cost and cost.krw) else None
        self.put("done", S.BannerDoneEvent(total=total, ok=self.totals["ok"], failed=self.totals["failed"],
                                           usd=usd, krw=krw, today=today))

    def work_list(self):
        """만들 사진 목록 [(raw, 사진, tipset)]. 세트 나누기에서 멈췄으면 None."""
        if not self.req["split"]:
            return [(raw, d, False) for raw, d in self.req["items"]]
        return self.split_items()

    def start_workers(self, work_items):
        """결과마다 스레드 하나. 취소되면 더 시작하지 않아요."""
        threads = []
        for i, (raw, d, tip) in enumerate(work_items):
            if self.cancel_event.is_set():
                break
            t = threading.Thread(target=self.work, args=(i, raw, d, tip), daemon=True)
            t.start()
            threads.append(t)
        return threads

    def run_all(self):
        if self.cancel_event.is_set():
            self.q.put(None)
            return
        work_items = self.work_list()
        if work_items is None:                   # split_items 가 취소 때는 이미 끝 표시를 넣었어요
            if not self.cancel_event.is_set():
                self.q.put(None)
            return
        n_items = len(self.req["items"])
        print(f"\n배너 요청: {len(work_items)}장" + (f" (사진 {n_items}장에서 세트 나눔)" if self.req["split"] else ""))
        for t in self.start_workers(work_items):
            t.join()
        if not self.cancel_event.is_set():
            self.done_event(len(work_items))
        self.q.put(None)

    def start(self):
        threading.Thread(target=self.run_all, daemon=True).start()

    async def events(self, request=None):
        completed = False
        try:
            yield ": start\n\n"
            last_keepalive = asyncio.get_running_loop().time()
            while True:
                if request is not None and await request.is_disconnected():
                    self.cancel_event.set()
                    break
                try:
                    item = await asyncio.to_thread(self.q.get, True, 0.5)
                except queue.Empty:
                    if asyncio.get_running_loop().time() - last_keepalive >= 15:
                        yield ": keep-alive\n\n"
                        last_keepalive = asyncio.get_running_loop().time()
                    continue
                if item is None:
                    completed = True
                    break
                kind, payload = item
                yield f"event: {kind}\ndata: {json.dumps(payload, ensure_ascii=False, default=str)}\n\n"
        finally:
            if not completed:
                self.cancel_event.set()
