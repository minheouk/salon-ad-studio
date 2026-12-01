"""세트 사진 -> 팁 하나씩 잘라 세운 사진 (1번 = 엄지 ... 5번 = 새끼)."""
import math

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from nailshot.sheet import keep_sheet_up
from nailshot.tip_clean import (TIP_CUT_COLOR_DIFF, TIP_RERANK_OK, TIP_RERANK_TRIES, TIP_RERANK_WARN, TIP_SURE_RATIO,
                                TIP_VERIFY_BELOW, _cut_by_circle, measure_recrop, orient_tip, tip_check, tip_clean,
                                tip_cut_straight, tip_pose, tip_score, tip_shape_mask)
from nailshot.tip_shape import same_size_tips

BG = (245, 245, 245)        # 팁 둘레를 하얗게 (세트 사진과 같은 느낌)
TIP_TERRITORY_MARGIN = 0.03  # 팁마다 자기 구역의 경계를 팁 길이의 이만큼 옆 팁 쪽으로 넉넉히 (자기 팁 가장자리가 잘리지 않게)
TIP_SHAPES = ("pointed", "square", "coffin", "round")
TIP_MIN_ASPECT = {"short": 0.95}        # 팁 모양으로 인정하는 최소 길이/폭 (기본 1.2 - 짧은 팁 · 엄지는 1.2 보다 뭉툭해요)
TIP_POINT_RATIO = 1.6         # 양 끝 폭이 이 배 넘게 차이 나면 '뾰족한 팁' (뾰족한 끝 = 손톱 끝)
TIP_POINT_WEAK = 1.3          # 세트 대부분이 거꾸로였을 때 같이 돌리는 덜 뾰족한 팁의 최소 폭 차이
TIP_HI_GROWS = (1.3, 1.6)     # 원본에서 다시 자를 때 자르는 범위 배율 - 차례로 넓혀 봐요 (팁이 창 밖으로 나가 직선으로 잘리지 않게)
TIP_HI_TERR_MARGIN = 0.10     # 원본에서 다시 자를 때 옆 팁과의 경계를 팁 길이의 이만큼 넉넉히 (경계 직선에 잘리지 않게)


def _pad(lst, n):
    lst = list(lst or [None] * n)[:n]
    return lst + [None] * (n - len(lst))


def sort_tip_points(pts, ends=None, bases=None, extras=None):
    """팁 중심점들을 왼쪽 -> 오른쪽(세로줄이면 위 -> 아래)으로 정렬해요. 모델이 준 순서를 믿지 않아요.
    -> (pts, ends, bases, extras). extras: 팁마다 값이 든 목록들 (폭 등) -> 같이 정렬해요."""
    pts = [(float(x), float(y)) for x, y in pts]
    n = len(pts)
    ends, bases = _pad(ends, n), _pad(bases, n)
    extras = [(list(e) + [None] * n)[:n] for e in (extras or [])]
    if n >= 2:
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        horizontal = (max(xs) - min(xs)) >= (max(ys) - min(ys))
        idx = sorted(range(n), key=(lambda k: (pts[k][0], pts[k][1])) if horizontal else (lambda k: (pts[k][1], pts[k][0])))
        pts, ends, bases = [pts[k] for k in idx], [ends[k] for k in idx], [bases[k] for k in idx]
        extras = [[e[k] for k in idx] for e in extras]
    return pts, ends, bases, extras


def _upright(vx, vy, deg=45):
    """방향 (vx, vy) 가 세로에서 deg 도 안이면 True."""
    return abs(vy) >= math.cos(math.radians(deg)) * (math.hypot(vx, vy) or 1.0)


def _up(d):
    """세로 방향 d 를 위쪽(-y)으로"""
    return (d[0], d[1]) if d[1] < 0 else (-d[0], -d[1])


def _flip_to(v, ref):
    """v 를 ref 쪽으로 (ref 가 없으면 그대로)"""
    if ref and v[0] * ref[0] + v[1] * ref[1] < 0:
        return -v[0], -v[1]
    return v


def tip_set_shape(hints):
    """세트 hints -> (luna 가 본 팁 모양 또는 None, 길이 또는 None)."""
    h = hints or {}
    s = h.get("shape") if h.get("shape") in TIP_SHAPES else ("pointed" if h.get("pointed") else None)
    ln = h.get("length") if h.get("length") in ("short", "medium", "long") else None
    return s, ln


def prune_extra_tips(pts, ends, bases, wids, refs, max_tips=5):
    """팁 점이 max_tips 보다 많으면 (3D 리본 · 캐릭터 파츠를 팁 하나로 잘못 봄 등) 가장 붙어 있는 두 점 중
    줄(팁 중심선)에서 더 벗어난 점(같으면 폭이 좁은 점)을 하나씩 빼요. 모두 왼쪽 -> 오른쪽 정렬된 목록."""
    pts, ends, bases, wids, refs = list(pts), list(ends), list(bases), list(wids), list(refs)
    dropped = []
    while len(pts) > max_tips:
        n_ = len(pts)
        mx = sum(p[0] for p in pts) / n_
        my = sum(p[1] for p in pts) / n_
        sxx = sum((p[0] - mx) ** 2 for p in pts)
        syy = sum((p[1] - my) ** 2 for p in pts)
        sxy = sum((p[0] - mx) * (p[1] - my) for p in pts)
        th = 0.5 * math.atan2(2 * sxy, sxx - syy)
        nx, ny = -math.sin(th), math.cos(th)                       # 줄에 수직인 방향
        off = [abs((p[0] - mx) * nx + (p[1] - my) * ny) for p in pts]
        gaps = [math.hypot(pts[k + 1][0] - pts[k][0], pts[k + 1][1] - pts[k][1]) for k in range(n_ - 1)]
        k = min(range(n_ - 1), key=lambda j: gaps[j])
        w = lambda j: float(wids[j] or 0) if j < len(wids) else 0.0
        a, b = k, k + 1
        drop = a if (off[a], -w(a)) > (off[b], -w(b)) else b
        dropped.append(drop)
        for lst in (pts, ends, bases, wids, refs):
            if drop < len(lst):
                del lst[drop]
    if dropped:
        print(f"  [팁 개수] 팁이 {len(pts) + len(dropped)}개 잡혀서, 바로 옆 팁과 붙어 있고 줄에서 벗어난 점 "
              f"{len(dropped)}개를 뺐어요 (3D 파츠를 팁으로 잘못 본 것)")
    return pts, ends, bases, wids, refs


def _axis_seg(x, y, e, b):
    """팁 축(뿌리 점 ~ 끝 점, 없으면 중심점)"""
    if e and b:
        return (float(e[0]), float(e[1])), (float(b[0]), float(b[1]))
    if e:
        return (float(e[0]), float(e[1])), (2 * x - float(e[0]), 2 * y - float(e[1]))
    return (x, y), (x, y)


def _seg_dist(s, xx, yy):
    (ax, ay), (bx, by) = s
    dx, dy = bx - ax, by - ay
    n = dx * dx + dy * dy
    u = np.clip(((xx - ax) * dx + (yy - ay) * dy) / n, 0, 1) if n > 1e-6 else 0.0
    return np.hypot(xx - (ax + u * dx), yy - (ay + u * dy))


def _upscale(t):
    """작은 팁 사진은 높이 512 로 키워요 (장식이 뭉개지지 않게) -> (사진, 배율)"""
    box, f = t.info.get("tip_box"), 512 / t.height
    cr_ = t.info.get("cut_rect")
    t = t.resize((max(1, round(t.width * f)), 512), Image.LANCZOS)
    if box:
        t.info["tip_box"] = tuple(v * f for v in box)
    if cr_:
        t.info["cut_rect"] = tuple(v * f for v in cr_)
    return t, f


class _Cropper:
    """세트 사진 1장의 팁 위치 정보 + 팁마다 잰 모양. make(k) 로 k번 팁 후보를 잘라요."""

    def __init__(self, img, hints, max_tips):
        h = hints or {}
        pts, ends, bases, (wids, refs) = sort_tip_points(h.get("pts") or [], h.get("ends"), h.get("bases") or [],
                                                         extras=[h.get("wids") or [], h.get("refs") or []])
        self.L = L = float(h.get("len") or 0)
        self.pointed_set = bool(h.get("pointed"))   # luna: 뾰족한 세트 -> 뾰족한 끝이 무조건 손톱 끝 (아래를 향해도)
        self.user_up = bool(h.get("user_up"))       # 사용자가 손톱 끝 방향을 정했어요 -> 사진 위 = 손톱 끝
        self.ok = len(pts) >= 2 and L > 4
        if not self.ok:
            return
        self.shape, self.tlen = tip_set_shape(hints)          # 세트의 팁 모양 · 길이 (luna) -> 모양에 맞는 기준으로 따요
        self.grow0 = float(h.get("grow0") or 1.0)     # 자르는 범위 기본 배율 (원본에서 다시 자를 때 넓게)
        self.terr_margin = float(h.get("terr_margin") or TIP_TERRITORY_MARGIN)
        self.img_scale = float(h.get("img_scale") or 1.0)   # 이 사진이 세트 사진의 몇 배인지 (원본에서 다시 자를 때)
        self.no_luna_len = bool(h.get("no_luna_len"))   # luna 길이를 점수 · 늘리기에 쓰지 않아요 (원본에서 다시 자를 때)
        if self.shape or self.tlen:
            print(f"  [팁 모양] 세트: {self.shape or '?'} / {self.tlen or '?'}")
        self.img = img.convert("RGB")
        self.W, self.H = self.img.size
        inside = lambda q: None if q is None else (min(max(float(q[0]), 0.0), self.W - 1.0),
                                                   min(max(float(q[1]), 0.0), self.H - 1.0))
        pts, ends, bases = [inside(q) for q in pts], [inside(q) for q in ends], [inside(q) for q in bases]
        if len(pts) > max_tips:
            pts, ends, bases, wids, refs = prune_extra_tips(pts, ends, bases, wids, refs, max_tips)
        self.pts, self.ends, self.bases, self.wids, self.refs = pts, ends, bases, wids, refs
        self.faded = Image.blend(self.img, Image.new("RGB", (self.W, self.H), BG), 0.85)
        self.arr = np.asarray(self.img)
        # 팁마다 자기 구역: 팁 축이 옆 팁 축보다 가까운 곳 -> 붙어 놓인 옆 팁 조각이 섞이지 않게
        self.segs = [_axis_seg(x, y, ends[k], bases[k]) for k, (x, y) in enumerate(pts)]
        self.terr = [self.territory(k, self.tbox(x, y)) for k, (x, y) in enumerate(pts)]
        self.measure_poses(TIP_MIN_ASPECT.get(self.tlen, 1.2))

    # ------------------------------------------------------------------ 구역 · 모양 재기
    def tbox(self, x, y):
        R = 1.6 * self.L
        return int(max(0, x - R)), int(max(0, y - R)), int(min(self.W, x + R)), int(min(self.H, y + R))

    def territory(self, k, box):
        """box(x0, y0, x1, y1) 안에서 k번 팁의 구역 (bool 배열)"""
        x0, y0, x1, y1 = box
        yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
        own = _seg_dist(self.segs[k], xx, yy)
        other = np.full_like(own, np.inf)
        for j in range(len(self.segs)):
            if j != k:
                other = np.minimum(other, _seg_dist(self.segs[j], xx, yy))
        return own <= other + self.terr_margin * self.L

    def own_image(self, k):
        """k번 팁 구역 밖(옆 팁)을 하얗게 흐린 세트 사진"""
        box = self.tbox(*self.pts[k])
        m = Image.fromarray(self.terr[k].astype(np.uint8) * 255).filter(ImageFilter.GaussianBlur(max(1.0, 0.015 * self.L)))
        im2 = self.img.copy()
        im2.paste(Image.composite(self.img.crop(box), self.faded.crop(box), m), box[:2])
        return im2

    def local_bg(self, x, y, R):
        """팁 둘레(반지름 R 원 위)의 배경색 - 모양을 잴 때 원 밖을 이 색으로 채워요 (회색 · 색 배경 사진도 OK)"""
        a = np.linspace(0, 2 * math.pi, 180, endpoint=False)
        xs = np.clip((x + R * np.cos(a)).astype(int), 0, self.W - 1)
        ys = np.clip((y + R * np.sin(a)).astype(int), 0, self.H - 1)
        return tuple(int(v) for v in np.median(self.arr[ys, xs], axis=0))

    def pose_at(self, k, min_aspect):
        """k번 팁 중심 둘레 원 안에서 팁 모양을 재요 -> (모양 또는 None, 둘레 배경색)"""
        x, y = self.pts[k]
        W, H, R = self.W, self.H, 0.75 * self.L
        bg = self.local_bg(x, y, R)
        circ = Image.new("L", (W, H), 0)
        ImageDraw.Draw(circ).ellipse((x - R, y - R, x + R, y + R), fill=255)
        ca = np.array(circ)                    # 옆 팁 구역은 배경색으로 (옆 팁과 한 덩어리로 재지 않게)
        tb = self.tbox(x, y)
        ca[tb[1]:tb[3], tb[0]:tb[2]][~self.terr[k]] = 0
        circ = Image.fromarray(ca)
        box = (int(max(0, x - R - 4)), int(max(0, y - R - 4)), int(min(W, x + R + 4)), int(min(H, y + R + 4)))
        mk = tip_shape_mask(Image.composite(self.img, Image.new("RGB", (W, H), bg), circ).crop(box))
        p = tip_pose(mk)
        if p and (p["length"] < min_aspect * p["width"] or p["length"] > 1.7 * self.L
                  or _cut_by_circle(mk, x - box[0], y - box[1], R)):
            return None, bg            # 팁 하나의 모양이 아니에요 (옆 팁과 붙은 덩어리, 원 밖으로 이어짐 등)
        if p:
            p["gx"] += box[0]
            p["gy"] += box[1]
        return p, bg

    def measure_poses(self, min_aspect):
        self.poses, self.bgs = [], []
        for k in range(len(self.pts)):
            p, bg = self.pose_at(k, min_aspect)
            self.poses.append(p)
            self.bgs.append(bg)
        # 긴 축이 같은 세트의 다른 팁들과 45도 넘게 다르면 잘못 딴 모양으로 봐요 (세트의 팁들은 거의 나란해요)
        for k, p in enumerate(self.poses):
            others = [q for j, q in enumerate(self.poses) if q and j != k]
            if p and len(others) >= 2:
                near = sorted(abs(p["vx"] * q["vx"] + p["vy"] * q["vy"]) for q in others)[len(others) // 2]
                if near < math.cos(math.radians(45)):
                    self.poses[k] = None
        # 세트 방향 = 좁은 끝이 확실한 팁들의 손톱 끝 방향 합
        sx = sum(p["vx"] for p in self.poses if p and p["ratio"] >= TIP_SURE_RATIO)
        sy = sum(p["vy"] for p in self.poses if p and p["ratio"] >= TIP_SURE_RATIO)
        self.set_dir = (sx, sy) if math.hypot(sx, sy) > 1e-6 else None

    # ------------------------------------------------------------------ 자르기
    def cut(self, src, fsrc, cx, cy, hw, hh, blur, bg=BG, inner=None):
        """(cx, cy) 둘레 hw x hh 만 또렷하게, 둘레(옆 팁 · 판)는 부드럽게 하얗게 -> (잘라낸 사진, 모양 재기용 사진)
        inner: 팁 자체의 반폭 · 반길이 -> 잘라낸 사진 안에서 팁이 차지하는 상자를 info["tip_box"] 로 들고 가요"""
        W, H = self.W, self.H
        px, py = hw * 1.25, hh * 1.12
        box = (int(max(0, cx - px)), int(max(0, cy - py)), int(min(W, cx + px)), int(min(H, cy + py)))
        if box[2] - box[0] < 8 or box[3] - box[1] < 8:
            return None, None
        m = Image.new("L", (W, H), 0)
        ImageDraw.Draw(m).rounded_rectangle((cx - hw, cy - hh, cx + hw, cy + hh), radius=int(hw * 0.8), fill=255)
        one = Image.composite(src, fsrc, m.filter(ImageFilter.GaussianBlur(blur))).crop(box)
        iw, ih = inner or (hw, hh)
        bw, bh = box[2] - box[0], box[3] - box[1]
        one.info["tip_box"] = (max(0.0, cx - iw - box[0]), max(0.0, cy - ih - box[1]),
                               min(bw, cx + iw - box[0]), min(bh, cy + ih - box[1]))
        # 또렷하게 남긴 창 (이 밖은 하얗게 흐림) - 팁이 이 창 끝에 닿으면 직선으로 잘린 거예요
        one.info["cut_rect"] = (max(0.0, cx - hw - box[0]), max(0.0, cy - hh - box[1]),
                                min(bw, cx + hw - box[0]), min(bh, cy + hh - box[1]))
        seg = Image.composite(src, Image.new("RGB", (W, H), bg), m).crop(box)
        return one, seg

    def turned(self, deg, cx, cy, base):
        if abs(((deg + 180) % 360) - 180) <= 1:
            return base, self.faded
        return (base.rotate(deg, resample=Image.BICUBIC, center=(cx, cy), fillcolor=BG),
                self.faded.rotate(deg, resample=Image.BICUBIC, center=(cx, cy), fillcolor=BG))

    def pose_axis(self, p, model_dir):
        """팁 모양으로 잰 축 -> (믿을 수 있는 모양 또는 None, 세로로 놓인 팁인지).
        끝 · 뿌리는 luna 대로. 팁 모양의 긴 축은 기울기를 정확히 맞추는 데만 써요"""
        up = _upright(p["vx"], p["vy"])
        sheet_up = up and (self.user_up or not self.pointed_set)
        if self.user_up and not sheet_up:
            return None, False                 # 사용자 방향 = 위인데 팁 모양 축이 누워 있으면 잘못 딴 모양
        if model_dir and not sheet_up:
            mn = math.hypot(*model_dir)
            mx, my = model_dir[0] / mn, model_dir[1] / mn
            if abs(p["vx"] * mx + p["vy"] * my) < math.cos(math.radians(35)):
                p = dict(p, vx=mx, vy=my)          # 모양 축이 luna 방향과 많이 다르면 luna 방향 그대로
        return p, sheet_up

    def pose_dir(self, p, model_dir):
        """-> (모양 또는 None, 손톱 끝 방향 (vx, vy))"""
        p, sheet_up = self.pose_axis(p, model_dir)
        if p is None:
            return None, None
        v = (p["vx"], p["vy"])
        if sheet_up:                   # 세로로 놓인 팁: 사진 위쪽 끝 = 손톱 끝 (기울기만 팁 모양대로)
            return p, _up(v)
        if self.pointed_set:           # 뾰족한 세트: 좁은 끝(뾰족한 끝) = 손톱 끝. 애매하면 luna 끝 점 쪽
            return p, (_flip_to(v, model_dir) if p["ratio"] < TIP_SURE_RATIO else v)
        if model_dir:                  # 손톱 끝 쪽 = luna 가 정한 쪽
            v = _flip_to(v, model_dir)
        elif p["ratio"] < TIP_SURE_RATIO:          # luna 방향이 없고 좁은 끝이 애매하면 세트 방향
            v = _flip_to(v, self.set_dir)
        return p, keep_sheet_up(*v)             # 위아래는 세트 사진에 놓인 그대로 (뒤집지 않아요)

    def cut_by_pose(self, p, v, grow, mine):
        L = self.L
        deg = math.degrees(math.atan2(v[1], v[0])) + 90.0       # 손톱 끝 방향 -> 위
        src, fsrc = self.turned(deg, p["gx"], p["gy"], mine)
        hw = max(0.5 * p["width"] * 1.35, 0.2 * L) * grow
        hh = max(0.5 * p["length"] * 1.12 + 0.04 * L, 0.58 * L) * grow   # 투명한 끝까지 여유 있게
        t, _ = self.cut(src, fsrc, p["gx"], p["gy"], hw, hh, max(1.5, L * 0.02),
                        inner=(0.5 * p["width"], 0.5 * p["length"]))
        return t

    def fallback_dir(self, d):
        """모양을 못 땄을 때 세울 방향: 인식 모델의 손톱 끝 점 -> 없으면 세트 방향"""
        if self.user_up:                   # 사용자 방향: 위 = 손톱 끝 (기울기만 luna 점대로, 45도 안)
            return (0.0, -1.0) if d is None or not _upright(*d) else _up(d)
        if self.pointed_set and d:         # 뾰족한 세트: luna 끝 점(뾰족한 끝) 방향 그대로
            return d
        if d is None or _upright(*d):      # 세로로 놓인 팁: 사진 위쪽 끝 = 손톱 끝
            d = (0.0, -1.0) if d is None else _up(d)
        return keep_sheet_up(*d)           # 위아래는 세트 사진에 놓인 그대로 (뒤집지 않아요)

    def cut_by_points(self, k, model_dir, grow, mine):
        L, (x, y) = self.L, self.pts[k]
        d = self.fallback_dir(model_dir or self.set_dir)
        src, fsrc = self.turned(math.degrees(math.atan2(d[1], d[0])) + 90.0, x, y, mine) if d else (mine, self.faded)
        gaps = [math.hypot(self.pts[j][0] - x, self.pts[j][1] - y) for j in (k - 1, k + 1) if 0 <= j < len(self.pts)]
        hw = max(0.30 * L, 0.5 * min(gaps) if gaps else 0.4 * L) * grow
        # 팁이 있을 법한 상자: 폭은 luna 가 잰 팁 폭 (없으면 옆 팁 간격), 길이는 자르는 범위 배율만큼 여유
        iw_ = 0.55 * float(self.wids[k]) if self.wids[k] else 0.8 * hw / grow
        one, seg = self.cut(src, fsrc, x, y, hw, 0.66 * L * grow, max(1.5, L * 0.03), self.bgs[k],
                            inner=(min(iw_, 0.8 * hw), 0.5 * L * self.grow0))
        if one is None:
            return None
        # 모양을 믿을 수 없어서 왔어요 -> 뒤집지 않고 기울기만 조금(20도까지) 고쳐요
        return orient_tip(one, seg, max_turn=10 if model_dir else 20, keep_up=True)

    def finish(self, k, t, e, b):
        """잘라 세운 팁 -> 키우고 팁 위치를 재서 가운데로 -> (팁 사진, 인식 모델이 잰 팁 길이(같은 배율))"""
        luna_len = math.hypot(e[0] - b[0], e[1] - b[1]) if e and b and not self.no_luna_len else None
        luna_wid = float(self.wids[k]) if self.wids[k] else None    # luna 가 잰 팁 폭 (같은 배율로 같이 키워요)
        f_ = 1.0
        if t.height < 512:
            t, f_ = _upscale(t)
            luna_len = luna_len * f_ if luna_len else luna_len
            luna_wid = luna_wid * f_ if luna_wid else luna_wid
        bx_ = t.info.get("tip_box")                 # 자른 가운데 = 팁 가운데
        cut_c = ((bx_[0] + bx_[2]) / 2, (bx_[1] + bx_[3]) / 2) if bx_ else (t.width / 2, t.height / 2)
        cut_r = t.info.get("cut_rect")
        t = tip_clean(t, luna_len, self.shape, self.tlen)
        t.info.update(cut_center=cut_c, bg_color=self.bgs[k], cut_rect=cut_r, luna_len=luna_len, luna_wid=luna_wid,
                      px_per_set=f_ * self.img_scale)      # 이 팁 사진 픽셀 / 세트 사진 픽셀 (팁 크기를 같게 맞출 때)
        return t, luna_len

    def make(self, k, grow=1.0, use_pose=True):
        """k번 팁 후보 하나 -> (팁 사진, 인식 모델이 잰 팁 길이) 또는 None.
        grow = 자르는 범위 배율, use_pose = 팁 모양으로 잰 방향 · 크기를 쓸지 (False = 인식 모델 점 기준)"""
        grow = grow * self.grow0
        x, y = self.pts[k]
        p, e, b = (self.poses[k] if use_pose else None), self.ends[k], self.bases[k]
        mine = self.own_image(k)
        # luna 가 인식한 방향: 손톱 뿌리(b) -> 손톱 끝(e). 뿌리가 없으면 중심 -> 끝
        o = b if b and e and math.hypot(e[0] - b[0], e[1] - b[1]) > 1 else (x, y)
        model_dir = (e[0] - o[0], e[1] - o[1]) if e and math.hypot(e[0] - o[0], e[1] - o[1]) > 1 else None
        t = None
        if p:
            p, v = self.pose_dir(p, model_dir)
            if p:
                t = self.cut_by_pose(p, v, grow, mine)
        if t is None:
            t = self.cut_by_points(k, model_dir, grow, mine)
            if t is None:
                return None
        return self.finish(k, t, e, b)

    # ------------------------------------------------------------------ 후보 고르기
    def retry(self, k, c0, s0, med):
        """첫 후보 점수가 낮으면 범위 · 기준을 바꿔 후보를 더 만들어 가장 좋은 것 -> (후보, 점수)"""
        best, best_s, tried = c0, s0, []
        for grow, use_pose in TIP_RERANK_TRIES:
            if use_pose and self.poses[k] is None:
                continue                   # 모양을 못 잰 팁: 모양 기준 후보 = 점 기준 후보와 같아요
            c = self.make(k, grow, use_pose)
            if c is None:
                continue
            s = tip_score(tip_check(*c), med)
            tried.append(round(s, 2))
            if s > best_s + 0.05:
                best, best_s = c, s
        print(f"  [팁 다시 고르기] {k + 1}번 팁: 첫 후보 점수 {s0:.2f} -> "
              f"후보 {tried} 중 {best_s:.2f}" + (" (그대로)" if best is c0 else ""))
        if best_s < TIP_RERANK_WARN:
            best[0].info["tip_doubt"] = True     # 후보 모두 별로예요 - 화면에 '확인 필요'
        return best, best_s

    def rerank(self, firsts):
        """팁마다 후보를 점수로 골라요. 첫 후보가 괜찮으면 그대로 - 의심스러울 때만 후보를 더 만들어요"""
        shapes = [tip_check(*c) for c in firsts]
        good = [s["aspect"] for s in shapes if s and s["penalty"] <= 0.5]
        med = sorted(good)[len(good) // 2] if len(good) >= 2 else None
        out = []
        for k, c0 in enumerate(firsts):
            best, best_s = c0, tip_score(shapes[k], med)
            if best_s < TIP_RERANK_OK:
                best, best_s = self.retry(k, c0, best_s, med)
            best[0].info["tip_score"] = best_s
            out.append(best[0])
        return out

    def verify_again(self, out, verify, hints, max_tips):
        """그래도 점수가 낮은 팁은 luna 에 세트 사진 + 잘린 결과를 보여주고 팁 위치를 다시 받아 한 번 더 잘라요"""
        doubt = [k for k, o in enumerate(out) if o.info.get("tip_score", 0) < TIP_VERIFY_BELOW]
        if not doubt:
            return
        try:
            fix = verify(self.img, self.pts, self.ends, self.bases, self.L, doubt, [out[k] for k in doubt]) or {}
        except Exception as e:
            print(f"  ! 팁 다시 확인(luna) 실패 - 그대로 써요: {type(e).__name__}: {str(e)[:150]}")
            return
        if not fix:
            return
        p2, e2, b2 = list(self.pts), list(self.ends), list(self.bases)
        for k, f in fix.items():
            p2[k], e2[k], b2[k] = f["pt"], f["end"], f["base"]
        again = tip_crops(self.img, dict(hints, pts=p2, ends=e2, bases=b2, wids=self.wids, refs=self.refs, hi=None),
                          max_tips, template=False)
        if len(again) != len(out):
            return
        for k in fix:
            s_old, s_new = out[k].info.get("tip_score", 0), again[k].info.get("tip_score", 0)
            use = s_new > s_old + 0.1
            print(f"  [팁 다시 확인] {k + 1}번 팁: luna 위치로 다시 자름 점수 {s_old:.2f} -> {s_new:.2f}"
                  + (" (바꿈)" if use else " (그대로)"))
            if use:
                out[k] = again[k]

    def hi_hints(self, hints, s):
        """원본(배율 s)에서 다시 자를 때 쓸 hints"""
        sc = lambda q: None if q is None else (q[0] * s, q[1] * s)
        h_hi = {kk: v for kk, v in hints.items() if kk not in ("hi", "hi_scale")}
        h_hi.update(pts=[sc(p) for p in self.pts], ends=[sc(p) for p in self.ends], bases=[sc(p) for p in self.bases],
                    wids=[(w or 0) * s for w in self.wids], refs=self.refs, len=self.L * s, no_luna_len=True,
                    img_scale=s, terr_margin=TIP_HI_TERR_MARGIN)
        return h_hi

    def recut_round(self, hi, h_hi, g, left, best, max_tips, n_out):
        """창 배율 g 로 원본에서 다시 잘라 left 팁의 가장 좋은 후보를 best 에 모아요. 더 못 하면 False"""
        try:
            again = tip_crops(hi, dict(h_hi, grow0=g), max_tips, template=False)
        except Exception as e:
            print(f"  ! 원본에서 다시 자르기 실패: {type(e).__name__}: {e}")
            return False
        if len(again) != n_out:
            return False
        for k in list(left):
            c = tip_reclean(again[k], self.shape, self.tlen)     # 넓은 창: 팁 상자를 팁 색으로 다시 잡고 둘레 다시 지우기
            sc_ = c.info.get("tip_score", tip_score(tip_check(c)))
            if not tip_cut_straight(c):
                best[k] = (c, sc_, g, True)
                left.remove(k)
            elif k not in best or sc_ > best[k][1]:
                best[k] = (c, sc_, g, False)
        return True

    def recut_straight(self, out, hi, hints, max_tips):
        """둥글지 않고 직선으로 잘린 팁 -> 올린 원본(고해상도 세트 사진)에서 그 팁만 창을 넓혀 다시 잘라요.
        직선으로 잘렸다 = 팁이 생각보다 커서 자르는 창 밖으로 나갔다 -> 창을 단계적으로 넓히고, luna 길이는 믿지 않아요"""
        cut_bad = [k for k, o in enumerate(out) if tip_cut_straight(o)]
        if not cut_bad:
            return
        s = float(hints.get("hi_scale") or 1.0)
        h_hi = self.hi_hints(hints, s)
        left, best = list(cut_bad), {}
        for g in TIP_HI_GROWS:
            if not left or not self.recut_round(hi, h_hi, g, left, best, max_tips, len(out)):
                break
        for k in cut_bad:
            if k not in best:
                continue
            c, _, g, ok_ = best[k]
            print(f"  [원본에서 다시 자르기] {k + 1}번 팁: 직선으로 잘림 -> 원본 {s:.1f}배 해상도 · 창 {g}배로 다시 자름 -> "
                  + ("둥글게 잘림 (바꿈)" if ok_ else "여전히 잘림 (그대로)"))
            if ok_:
                out[k] = c


def tip_crops(img, hints, max_tips=5, verify=None, template=True):
    """세트 사진 + 팁 중심점들 -> 팁 하나씩 분리한 사진 목록 [1번=엄지, 2번=검지, 3번=중지, 4번=약지, 5번=새끼].
    - 방향 통일: 팁의 긴 쪽 = 손톱 길이 방향 -> 세로로 세우고, 세로로 놓인 팁은 세트 사진의 위쪽 끝 = 손톱 끝 -> 위
      (뾰족한 세트는 뾰족한 끝 = 손톱 끝). 모양을 못 딴 팁은 인식 모델의 손톱 끝 점 -> 없으면 세트의 방향으로 세워요
    - 디자인 픽셀은 바꾸지 않아요: 돌리기 · 자르기 · 크기 키우기만 (색 보정 · 덧칠 없음)
    - 순서: 사진에 보이는 그대로 왼쪽 -> 오른쪽(세로줄이면 위 -> 아래) = 엄지 -> 새끼
    - 팁 하나만 또렷하게 남기고 둘레(옆 팁 · 판)는 부드럽게 하얗게 해요
    verify: 점수가 낮은 팁을 인식 모델(luna)에 다시 확인받는 함수 (OpenAIModel.verify_tips). None 이면 안 해요.
    template: True = 마지막 다듬기(원본에서 다시 자르기 · 같은 크기 맞추기)까지. 못 자르면 []."""
    c = _Cropper(img, hints, max_tips)
    if not c.ok:
        return []
    firsts = [c.make(k) for k in range(len(c.pts))]
    if any(x is None for x in firsts):
        return []
    out = c.rerank(firsts)
    if verify:
        c.verify_again(out, verify, hints, max_tips)
    hi = (hints or {}).get("hi")
    if hi is None and template:          # 더 큰 원본이 없으면 같은 사진에서 창만 넓혀 다시 잘라요
        hi, hints = c.img, dict(hints or {}, hi_scale=1.0)
    if hi is not None:
        c.recut_straight(out, hi, hints, max_tips)
    out = out if c.user_up else point_tips_up(out)     # 사용자 방향을 정했으면 뒤집지 않아요
    return same_size_tips(out) if template else out    # 세트의 팁을 가장 큰 팁 크기 기준으로 같은 크기 · 같은 배율로


def _tip_end_widths(t):
    """잘라 세운 팁 -> (위 끝 폭, 아래 끝 폭) (팁 모양 마스크로) 또는 None."""
    mk = t.info.get("tip_mask")
    if mk is None:
        return None
    ys, xs = np.nonzero(mk)
    if len(xs) < 200:
        return None
    y0, y1 = ys.min(), ys.max()
    L = float(y1 - y0 + 1)
    w = lambda f: float((mk[int(y0 + f * L)] > 0).sum())
    return (w(0.06) + w(0.12)) / 2, (w(0.88) + w(0.94)) / 2


def _turn180(t):
    """팁 사진을 180도 돌려요 (팁 모양 · 상자 · 지우기 전 사진도 같이)."""
    out = t.rotate(180)
    out.info.update({k: v for k, v in t.info.items() if k not in ("tip_mask", "tip_box", "tip_raw")})
    w, h = t.size
    if t.info.get("tip_mask") is not None:
        out.info["tip_mask"] = np.ascontiguousarray(t.info["tip_mask"][::-1, ::-1])
    if t.info.get("tip_box"):
        x0, y0, x1, y1 = t.info["tip_box"]
        out.info["tip_box"] = (w - x1, h - y1, w - x0, h - y0)
    if t.info.get("tip_raw") is not None:
        out.info["tip_raw"] = t.info["tip_raw"].rotate(180)
    if t.info.get("cut_rect"):
        x0, y0, x1, y1 = t.info["cut_rect"]
        out.info["cut_rect"] = (w - x1, h - y1, w - x0, h - y0)
    if t.info.get("cut_center"):
        out.info["cut_center"] = (w - t.info["cut_center"][0], h - t.info["cut_center"][1])
    out.info["point_flipped"] = True
    return out


def point_tips_up(tips):
    """뾰족한 팁은 뾰족한 끝이 위(= 손톱 끝)로 오게 돌려요. 세트의 뾰족한 팁 대부분이 거꾸로였으면
    (세트를 거꾸로 놓고 찍음) 덜 뾰족한 팁도 좁은 끝이 아래면 같이 돌려요."""
    if not tips:
        return tips
    ws = [_tip_end_widths(t) for t in tips]
    strong = [i for i, v in enumerate(ws) if v and max(v) >= TIP_POINT_RATIO * max(1.0, min(v))]
    down = [i for i in strong if ws[i][1] < ws[i][0]]
    set_down = len(strong) >= 2 and len(down) > len(strong) / 2
    out = list(tips)
    for i, v in enumerate(ws):
        if not v or v[1] >= v[0]:
            continue                                   # 좁은 끝이 이미 위
        if i in strong or (set_down and v[0] >= TIP_POINT_WEAK * max(1.0, v[1])):   # 거의 같은 폭이면 그대로 (투명한 끝일 수 있어요)
            out[i] = _turn180(tips[i])
            print(f"  [뾰족한 끝 = 손톱 끝] {i + 1}번 팁을 180도 돌려요 (좁은 끝이 아래였어요: 폭 {v[0]:.0f} / {v[1]:.0f})")
    return out


def tip_reclean(t, shape=None, tlen=None):
    """잘라 세운 팁 -> 팁 색 픽셀(둘레 배경 · 흐린 배경과 다른 곳)의 가운데 덩어리로 '팁 상자'를 다시 잡고 둘레를 다시 지운 팁.
    원본에서 넓게 다시 자른 팁에 써요 (넓은 창에서는 처음 상자가 너무 커서 배경까지 팁으로 따요). 못 하면 t 그대로."""
    raw = t.info.get("tip_raw")
    raw = raw if raw is not None else t
    bg = t.info.get("bg_color")
    if bg is None:
        return t
    a = np.asarray(raw.convert("RGB")).astype(np.int16)
    h, w = a.shape[:2]
    bgv = np.array(bg, np.float32)
    refs_ = np.stack([bgv, 0.15 * bgv + 0.85 * 245.0, np.full(3, 245.0, np.float32)]).astype(np.int16)
    dist = np.min(np.stack([np.abs(a - r_).sum(axis=2) for r_ in refs_]), axis=0)
    fg = (dist > TIP_CUT_COLOR_DIFF).astype(np.uint8)
    fg = cv2.morphologyEx(fg, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(fg)
    if n < 2:
        return t
    cx, cy = w / 2, h / 2
    c = lab[int(cy), int(cx)] or max(range(1, n), key=lambda i: st[i, cv2.CC_STAT_AREA])
    x, y, bw, bh = st[c, 0], st[c, 1], st[c, 2], st[c, 3]
    if bw * bh < 0.01 * w * h:
        return t
    py = 0.06 * bh                                   # 투명한 끝은 색이 옅어요 - 길이 쪽으로 조금 여유
    src = raw.copy()
    src.info.update({k: v for k, v in t.info.items() if k not in ("tip_mask", "tip_raw", "tip_box")})
    src.info["tip_box"] = (float(x), max(0.0, y - py), float(x + bw), min(float(h), y + bh + py))
    out = tip_clean(src, None, shape, tlen, recrop=False)
    if out.info.get("tip_mask") is None:
        return t
    # 팁 따기가 가는 끝(뾰족한 끝 등)을 놓쳐도 팁 색 덩어리는 다 들어가게 (둘을 합친 볼록 껍질)
    comp = (lab == c).astype(np.uint8)
    cs, _ = cv2.findContours(np.maximum(out.info["tip_mask"] > 0, comp > 0).astype(np.uint8),
                             cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if cs:
        hull = cv2.convexHull(np.vstack(cs))
        mk = np.zeros((h, w), np.uint8)
        cv2.fillPoly(mk, [hull], 255)
        bx, by, bw2, bh2 = cv2.boundingRect(hull)
        out.info["tip_mask"] = mk
        out.info["tip_box"] = (float(bx), float(by), float(bx + bw2), float(by + bh2))
    out.info.update({k: v for k, v in t.info.items() if k not in ("tip_mask", "tip_raw", "tip_box", "tip_shape")})
    return measure_recrop(out, out.info["tip_mask"], out.info["tip_box"], shape)   # 팁이 가운데 오게 다시 자르기
