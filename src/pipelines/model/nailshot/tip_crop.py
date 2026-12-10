"""세트 사진 -> 팁 하나씩 잘라 세우기."""
import math

from nailshot.nail_ref import NAIL_REF_USE, apply_tip_shape
from nailshot.sheet import keep_sheet_up
from nailshot.tip_clean import (
    TIP_CLEAN,
    TIP_CUT_COLOR_DIFF,
    TIP_MEASURE_ONLY,
    TIP_RERANK,
    TIP_RERANK_OK,
    TIP_RERANK_TRIES,
    TIP_RERANK_WARN,
    TIP_SURE_RATIO,
    TIP_VERIFY,
    TIP_VERIFY_BELOW,
    TIP_VERIFY_MAX_MOVE,
    _cut_by_circle,
    measure_recrop,
    orient_tip,
    tip_check,
    tip_clean,
    tip_cut_straight,
    tip_pose,
    tip_score,
    tip_shape_mask,
)
from nailshot.tip_decor import DECOR_KINDS, DECOR_PAD, DECOR_SPILL, DECOR_TERR_MARGIN, decor_spill
from nailshot.tip_shape import TIP_SAME_SIZE, same_size_tips


def sort_tip_points(pts, ends=None, bases=None, extras=None):
    """팁 중심점들을 왼쪽 -> 오른쪽(세로줄이면 위 -> 아래)으로 정렬해요. 모델이 준 순서를 믿지 않아요.
    ends(팁마다 손톱 끝 점)가 있으면 같이 정렬해서 (pts, ends) 로 돌려줘요.
    extras: 팁마다 값이 든 목록들 (폭 등) -> 같이 정렬해서 맨 뒤에 붙여 돌려줘요."""
    if extras is not None:
        n = len(pts)
        tagged = [(float(x), float(y)) for x, y in pts]
        idx_pts, idx_e, idx_b = sort_tip_points(tagged, list(range(n)), bases if bases is not None else [None] * n)
        order = list(idx_e)                                   # ends 자리에 번호를 넣어 정렬 순서를 알아내요
        ends = list(ends or [None] * n)[:n] + [None] * max(0, n - len(ends or []))
        ex = [[(list(e) + [None] * n)[k] for k in order] for e in extras]
        return idx_pts, [ends[k] for k in order], idx_b, ex
    pts = [(float(x), float(y)) for x, y in pts]
    ends = list(ends or [None] * len(pts))[:len(pts)]
    ends += [None] * (len(pts) - len(ends))
    want_bases = bases is not None
    bases = list(bases or [None] * len(pts))[:len(pts)]
    bases += [None] * (len(pts) - len(bases))
    if len(pts) >= 2:
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        horizontal = (max(xs) - min(xs)) >= (max(ys) - min(ys))
        idx = sorted(range(len(pts)), key=(lambda k: (pts[k][0], pts[k][1])) if horizontal else (lambda k: (pts[k][1], pts[k][0])))
        pts, ends, bases = [pts[k] for k in idx], [ends[k] for k in idx], [bases[k] for k in idx]
    return (pts, ends, bases) if want_bases else (pts, ends)


TIP_SHEET_UP = True       # 세트 사진에 세로로(세로에서 45도 안) 놓인 팁은 사진 위쪽 끝 = 손톱 끝(tip), 아래쪽 끝 = 손톱 뿌리(base).


def _upright(vx, vy, deg=45):
    """방향 (vx, vy) 가 세로에서 deg 도 안이면 True."""
    import math
    return abs(vy) >= math.cos(math.radians(deg)) * (math.hypot(vx, vy) or 1.0)


TIP_TERRITORY = True        # 팁마다 '자기 구역'(옆 팁보다 자기 팁 축에 더 가까운 곳)만 써요 -> 붙어 놓인 옆 팁 조각이 섞이지 않게

TIP_POSE_SIZE_CHECK = True  # 팁 모양으로 잰 크기를 luna 크기와 대조해요 (판 · 그림자까지 팁으로 잡은 모양은 안 써요)

TIP_POSE_MAX_WIDTH = 1.3    # 잰 팁 폭이 luna 팁 폭의 이 배를 넘으면 그 모양은 안 써요 (점 기준으로 잘라요)

TIP_POSE_MAX_LEN = 1.2      # 잰 팁 길이가 세트 팁 길이(luna · 행 확인)의 이 배를 넘으면 그 모양은 안 써요

TIP_TERRITORY_MARGIN = 0.03 # 구역 경계를 팁 길이의 이만큼 옆 팁 쪽으로 넉넉히 (자기 팁 가장자리가 잘리지 않게)

TIP_SHAPE_AWARE = True      # luna 가 본 세트의 팁 모양(shape) · 길이(length)에 맞춰 팁 따기 기준을 바꿔요 (끄면 예전 그대로)

TIP_SHAPES = ("pointed", "square", "coffin", "round")

TIP_MIN_ASPECT = {"short": 0.95}        # 팁 모양으로 인정하는 최소 길이/폭 (기본 1.2 - 짧은 팁 · 엄지는 1.2 보다 뭉툭해요)


def tip_set_shape(hints):
    """세트 hints -> (shape 또는 None, length 또는 None). TIP_SHAPE_AWARE 가 꺼져 있으면 (None, None)."""
    if not TIP_SHAPE_AWARE:
        return None, None
    h = hints or {}
    # 팁 자르기는 luna 가 실제로 본 모양 · 길이로 (표본 이름은 표본에 맞춘 값이라 짧은 팁도 medium 이 될 수 있어요)
    shape, length = h.get("luna_shape") or h.get("shape"), h.get("luna_length") or h.get("length")
    s = shape if shape in TIP_SHAPES else ("pointed" if h.get("pointed") else None)
    ln = length if length in ("short", "medium", "long") else None
    return s, ln


PRUNE_INNER_GAP = 0.6   # 가장 좁은 팁 간격이 보통 간격(중앙값)의 이 비율보다 좁으면 '팁 안의 3D 파츠를 팁으로 잘못 봄'


def prune_extra_tips(pts, ends, bases, wids, refs, max_tips=5, size=None):
    """팁 점이 max_tips 보다 많으면 줄여요. 모두 왼쪽 -> 오른쪽 정렬된 목록.
    ① 팁 간격이 고르면 (= 세트 사진 가장자리에 옆 세트의 팁이 걸린 것): 세트 사진 가운데에 가장 가까운
       연속된 max_tips 개만 남기고 양 끝의 점을 빼요 (진짜 팁을 빼지 않게)
    ② 바로 옆 팁과 유난히 붙어 있는 점이 있으면 (3D 리본 · 캐릭터 파츠를 팁 하나로 잘못 봄 등): 가장 붙어 있는 두 점 중
       줄(팁 중심선)에서 더 벗어난 점(같으면 폭이 좁은 점)을 하나씩 빼요."""
    import math
    pts, ends, bases, wids, refs = list(pts), list(ends), list(bases), list(wids), list(refs)
    dropped = []
    while size and len(pts) > max_tips:
        n_ = len(pts)
        gaps = sorted(math.hypot(pts[k + 1][0] - pts[k][0], pts[k + 1][1] - pts[k][1]) for k in range(n_ - 1))
        if gaps[0] < PRUNE_INNER_GAP * gaps[len(gaps) // 2]:
            break                                                  # 붙어 있는 점이 있어요 -> ②
        cx, cy = size[0] / 2.0, size[1] / 2.0
        horiz = abs(pts[-1][0] - pts[0][0]) >= abs(pts[-1][1] - pts[0][1])
        mid = lambda s: (sum(p[0] for p in pts[s:s + max_tips]) / max_tips - cx) if horiz \
            else (sum(p[1] for p in pts[s:s + max_tips]) / max_tips - cy)
        start = min(range(n_ - max_tips + 1), key=lambda s: abs(mid(s)))
        keep = set(range(start, start + max_tips))
        gone = [j for j in range(n_) if j not in keep]
        for lst in (pts, ends, bases, wids, refs):
            lst[:] = [v for j, v in enumerate(lst) if j in keep or j >= n_]
        print(f"  [팁 개수] 팁이 {n_}개 잡혔는데 간격이 고르게 떨어져 있어서, 세트 사진 가장자리의 "
              f"{', '.join(str(j + 1) for j in gone)}번째 점(옆 세트 팁)을 뺐어요")
    while len(pts) > max_tips:
        n_ = len(pts)
        mx = sum(p[0] for p in pts) / n_; my = sum(p[1] for p in pts) / n_
        sxx = sum((p[0] - mx) ** 2 for p in pts); syy = sum((p[1] - my) ** 2 for p in pts)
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


def _up(d):
    """방향 d 를 위쪽(사진 y 가 줄어드는 쪽)으로."""
    return (d[0], d[1]) if d[1] < 0 else (-d[0], -d[1])


def _flip_toward(v, ref):
    """v 를 ref 쪽으로 (반대 방향이면 뒤집어요). ref 가 없으면 그대로."""
    return (-v[0], -v[1]) if ref and v[0] * ref[0] + v[1] * ref[1] < 0 else v


def _axis_seg(pt, e, b):
    """팁 축 (끝 점, 뿌리 점). 뿌리가 없으면 중심의 반대쪽, 끝도 없으면 중심 한 점."""
    x, y = pt
    if e and b:
        return (float(e[0]), float(e[1])), (float(b[0]), float(b[1]))
    if e:
        return (float(e[0]), float(e[1])), (2 * x - float(e[0]), 2 * y - float(e[1]))
    return (x, y), (x, y)


def _seg_dist(s, xx, yy):
    """점들(xx, yy)에서 선분 s 까지의 거리."""
    import numpy as np
    (ax, ay), (bx, by) = s
    dx, dy = bx - ax, by - ay
    n = dx * dx + dy * dy
    u = np.clip(((xx - ax) * dx + (yy - ay) * dy) / n, 0, 1) if n > 1e-6 else 0.0
    return np.hypot(xx - (ax + u * dx), yy - (ay + u * dy))


def _scale_info(t, f, keys=("tip_box", "cut_rect")):
    for key in keys:
        v = t.info.get(key)
        if v:
            t.info[key] = tuple(x * f for x in v)


class _Cropper:
    """tip_crops 한 번의 상태 (세트 사진 · 팁 점 · 팁마다 구역과 모양)."""

    BG = (245, 245, 245)

    def __init__(self, img, hints, max_tips):
        from PIL import Image
        h = hints or {}
        self.pts, self.ends, self.bases, (self.wids, self.refs) = sort_tip_points(
            h.get("pts") or [], h.get("ends"), h.get("bases") or [], extras=[h.get("wids") or [], h.get("refs") or []])
        self.L = float(h.get("len") or 0)
        self.pointed_set = bool(h.get("pointed"))   # luna: 뾰족한 세트 -> 뾰족한 끝이 무조건 손톱 끝 (아래를 향해도)
        self.user_up = bool(h.get("user_up"))       # 사용자가 손톱 끝 방향을 정했어요 -> 사진 위 = 손톱 끝 (자동 판단 안 씀)
        self.layouts = [L for L in (h.get("layouts") or []) if L and L[1] is not None]   # luna 팁별 디자인 배치 (세트 확인)
        self.ok = len(self.pts) >= 2 and self.L > 4
        if not self.ok:
            return
        self.shape, self.tlen = tip_set_shape(hints)          # 세트의 팁 모양 · 길이 (luna) -> 모양에 맞는 기준으로 따요
        self.grow0 = float(h.get("grow0") or 1.0)     # 자르는 범위 기본 배율 (원본에서 다시 자를 때 넓게)
        self.terr_margin = float(h.get("terr_margin") or TIP_TERRITORY_MARGIN)
        self.img_scale = float(h.get("img_scale") or 1.0)   # 이 사진이 세트 사진의 몇 배인지 (원본에서 다시 자를 때)
        self.no_luna_len = bool(h.get("no_luna_len"))   # luna 길이를 점수 · 늘리기에 쓰지 않아요 (원본에서 다시 자를 때)
        self.min_aspect = TIP_MIN_ASPECT.get(self.tlen, 1.2)
        if self.shape or self.tlen:
            print(f"  [팁 모양] 세트: {self.shape or '?'} / {self.tlen or '?'}")
        self.img = img.convert("RGB")
        self.W, self.H = self.img.size
        self._clip_points(max_tips)
        self.faded = Image.blend(self.img, Image.new("RGB", (self.W, self.H), self.BG), 0.85)   # 팁 둘레를 하얗게
        import numpy as np
        self.arr = np.asarray(self.img)
        # 팁마다 자기 구역: 팁 축(뿌리 점 ~ 끝 점, 없으면 중심점)이 옆 팁 축보다 가까운 곳
        self.segs = [_axis_seg(p, self.ends[k], self.bases[k]) for k, p in enumerate(self.pts)]
        self.terr = [self.territory(k, self.tbox(x, y)) if TIP_TERRITORY and len(self.pts) >= 2 else None
                     for k, (x, y) in enumerate(self.pts)]
        self.poses, self.bgs = self._measure_poses()
        # 세트 방향 = 좁은 끝이 확실한 팁들의 손톱 끝 방향 합
        sx = sum(p["vx"] for p in self.poses if p and p["ratio"] >= TIP_SURE_RATIO)
        sy = sum(p["vy"] for p in self.poses if p and p["ratio"] >= TIP_SURE_RATIO)
        self.set_dir = (sx, sy) if math.hypot(sx, sy) > 1e-6 else None

    def _clip_points(self, max_tips):
        W, H = self.W, self.H

        def inside(q):            # 인식 모델 점이 사진 밖으로 나가도 사진 안으로 (자르기 오류 방지)
            return None if q is None else (min(max(float(q[0]), 0.0), W - 1.0), min(max(float(q[1]), 0.0), H - 1.0))
        pts, ends, bases = [inside(q) for q in self.pts], [inside(q) for q in self.ends], [inside(q) for q in self.bases]
        wids, refs = self.wids, self.refs
        if len(pts) > max_tips:
            pts, ends, bases, wids, refs = prune_extra_tips(pts, ends, bases, wids, refs, max_tips, size=(W, H))
        self.pts, self.ends, self.bases = pts[:max_tips], ends[:max_tips], bases[:max_tips]
        self.wids, self.refs = wids[:max_tips], refs[:max_tips]

    # ------------------------------------------------------------------ 구역 · 배경
    def territory(self, k, box, margin=None, edge=False):
        """box(x0, y0, x1, y1) 안에서 k번 팁의 구역 (bool 배열). margin = 옆 팁 쪽으로 넉넉히 (팁 길이 비율)
        edge = 맨 끝 팁의 바깥쪽에도 같은 간격으로 가상의 옆 팁을 둬요 (바깥쪽 판 · 글자 · 배경까지 구역이 열리지 않게)"""
        import numpy as np
        x0, y0, x1, y1 = box
        yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
        own = _seg_dist(self.segs[k], xx, yy)
        other = np.full_like(own, np.inf)
        for j in range(len(self.segs)):
            if j != k:
                other = np.minimum(other, _seg_dist(self.segs[j], xx, yy))
        for sg in (self._edge_segs(k) if edge else []):
            other = np.minimum(other, _seg_dist(sg, xx, yy))
        return own <= other + (self.terr_margin if margin is None else margin) * self.L

    def _edge_segs(self, k):
        """맨 왼쪽 · 맨 오른쪽 팁의 바깥쪽 가상 옆 팁 축 (팁 간격의 가운데 값만큼 옮긴 자기 축)"""
        n = len(self.pts)
        if n < 2 or 0 < k < n - 1:
            return []
        steps = sorted(((self.pts[j + 1][0] - self.pts[j][0], self.pts[j + 1][1] - self.pts[j][1]) for j in range(n - 1)),
                       key=lambda v: math.hypot(*v))
        dx, dy = steps[len(steps) // 2]
        sgn = -1.0 if k == 0 else 1.0
        (ax, ay), (bx, by) = self.segs[k]
        return [((ax + sgn * dx, ay + sgn * dy), (bx + sgn * dx, by + sgn * dy))]

    def tbox(self, x, y):
        R = 1.6 * self.L
        return (int(max(0, x - R)), int(max(0, y - R)), int(min(self.W, x + R)), int(min(self.H, y + R)))

    def own_image(self, k, extra=None):
        """k번 팁 구역 밖(옆 팁)을 하얗게 흐린 세트 사진. extra = 구역에 더할 곳 (튀어나온 장식 - 옆 팁 쪽이어도 흐리지 않게)"""
        import numpy as np
        from PIL import Image, ImageFilter
        if self.terr[k] is None:
            return self.img
        box = self.tbox(*self.pts[k])
        terr = self.terr[k] if extra is None or extra.shape != self.terr[k].shape else (self.terr[k] | extra)
        m = Image.fromarray(terr.astype(np.uint8) * 255).filter(ImageFilter.GaussianBlur(max(1.0, 0.015 * self.L)))
        im2 = self.img.copy()
        im2.paste(Image.composite(self.img.crop(box), self.faded.crop(box), m), box[:2])
        return im2

    def local_bg(self, x, y, R):
        """팁 둘레(반지름 R 원 위)의 배경색 - 모양을 잴 때 원 밖을 이 색으로 채워요 (회색 · 색 배경 사진도 OK)"""
        import numpy as np
        a = np.linspace(0, 2 * math.pi, 180, endpoint=False)
        xs = np.clip((x + R * np.cos(a)).astype(int), 0, self.W - 1)
        ys = np.clip((y + R * np.sin(a)).astype(int), 0, self.H - 1)
        return tuple(int(v) for v in np.median(self.arr[ys, xs], axis=0))

    # ------------------------------------------------------------------ ① 팁마다 모양 재기
    def _pose_at(self, k, bg):
        """팁 중심 둘레 원 안에서 팁 모양을 따서 긴 축 · 좁은 끝 -> pose 또는 None"""
        import numpy as np
        from PIL import Image, ImageDraw
        x, y = self.pts[k]
        R = 0.75 * self.L
        circ = Image.new("L", (self.W, self.H), 0)
        ImageDraw.Draw(circ).ellipse((x - R, y - R, x + R, y + R), fill=255)
        if self.terr[k] is not None:           # 옆 팁 구역은 배경색으로 (옆 팁과 한 덩어리로 재지 않게)
            ca = np.array(circ)
            tb = self.tbox(x, y)
            sub = ca[tb[1]:tb[3], tb[0]:tb[2]]
            sub[~self.terr[k]] = 0
            circ = Image.fromarray(ca)
        box = (int(max(0, x - R - 4)), int(max(0, y - R - 4)), int(min(self.W, x + R + 4)), int(min(self.H, y + R + 4)))
        mk = tip_shape_mask(Image.composite(self.img, Image.new("RGB", (self.W, self.H), bg), circ).crop(box))
        p = tip_pose(mk)
        if p and (p["length"] < self.min_aspect * p["width"] or p["length"] > 1.7 * self.L
                  or _cut_by_circle(mk, x - box[0], y - box[1], R) or self._pose_too_big(k, p)):
            return None                     # 팁 하나의 모양이 아니에요 (옆 팁과 붙은 덩어리, 원 밖으로 이어짐 등)
        if p:
            p["gx"] += box[0]
            p["gy"] += box[1]
        return p

    def _pose_too_big(self, k, p):
        """잰 팁 모양이 luna 크기보다 많이 크면 판 · 그림자 음영까지 팁으로 잡은 거예요 (그 크기 · 기울기로 자르면 판이 비쳐요)"""
        if not TIP_POSE_SIZE_CHECK:
            return False
        w = float(self.wids[k] or 0)
        return (w > 0 and p["width"] > TIP_POSE_MAX_WIDTH * w) or p["length"] > TIP_POSE_MAX_LEN * self.L

    def _measure_poses(self):
        bgs = [self.local_bg(x, y, 0.75 * self.L) for x, y in self.pts]
        poses = [self._pose_at(k, bgs[k]) for k in range(len(self.pts))]
        # 긴 축이 같은 세트의 다른 팁들과 45도 넘게 다르면 잘못 딴 모양으로 봐요 (세트의 팁들은 거의 나란해요)
        for k, p in enumerate(poses):
            others = [q for j, q in enumerate(poses) if q and j != k]
            if p and len(others) >= 2:
                near = sorted(abs(p["vx"] * q["vx"] + p["vy"] * q["vy"]) for q in others)[len(others) // 2]
                if near < math.cos(math.radians(45)):
                    poses[k] = None
        return poses, bgs

    # ------------------------------------------------------------------ 자르기
    def cut(self, src, fsrc, cx, cy, hw, hh, blur, bg=None, inner=None):
        """(cx, cy) 둘레 hw x hh 만 또렷하게, 둘레(옆 팁 · 판)는 부드럽게 하얗게 -> (잘라낸 사진, 모양 재기용 사진)
        inner: 팁 자체의 반폭 · 반길이 -> 잘라낸 사진 안에서 팁이 차지하는 상자를 info["tip_box"] 로 들고 가요 (붙일 때 씀)"""
        from PIL import Image, ImageDraw, ImageFilter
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
        seg = Image.composite(src, Image.new("RGB", (W, H), bg or self.BG), m).crop(box)
        return one, seg

    def turned(self, deg, cx, cy, base=None):
        from PIL import Image
        base = base or self.img
        if abs(((deg + 180) % 360) - 180) <= 1:
            return base, self.faded
        return (base.rotate(deg, resample=Image.BICUBIC, center=(cx, cy), fillcolor=self.BG),
                self.faded.rotate(deg, resample=Image.BICUBIC, center=(cx, cy), fillcolor=self.BG))

    # ------------------------------------------------------------------ 손톱 끝 방향
    @staticmethod
    def _align_to_model(p, model_dir):
        """끝 · 뿌리는 luna 대로. 팁 모양의 긴 축은 기울기를 정확히 맞추는 데만 써요"""
        mn = math.hypot(*model_dir)
        mx, my = model_dir[0] / mn, model_dir[1] / mn
        if abs(p["vx"] * mx + p["vy"] * my) < math.cos(math.radians(35)):
            return dict(p, vx=mx, vy=my)          # 모양 축이 luna 방향과 많이 다르면 luna 방향 그대로
        return p

    def _pose_dir(self, p, model_dir):
        """팁 모양으로 잰 축 -> 손톱 끝 방향 (vx, vy). 모양을 믿을 수 없으면 None."""
        if p is None:
            return None
        sheet_up = _upright(p["vx"], p["vy"]) and ((TIP_SHEET_UP and not self.pointed_set) or self.user_up)
        if sheet_up:                                   # 세로로 놓인 팁: 사진 위쪽 끝 = 손톱 끝 (기울기만 팁 모양대로)
            return _up((p["vx"], p["vy"]))
        if self.user_up:
            return None                               # 사용자 방향 = 위인데 팁 모양 축이 누워 있으면 잘못 딴 모양 -> ② 로
        if model_dir:
            p = self._align_to_model(p, model_dir)
        v = (p["vx"], p["vy"])
        if self.pointed_set:                           # 뾰족한 세트: 좁은 끝(뾰족한 끝) = 손톱 끝. 애매하면 luna 끝 점 쪽
            return _flip_toward(v, model_dir) if p["ratio"] < TIP_SURE_RATIO else v
        if model_dir:                                  # 손톱 끝 쪽 = luna 가 정한 쪽
            v = _flip_toward(v, model_dir)
        elif p["ratio"] < TIP_SURE_RATIO:              # luna 방향이 없고 좁은 끝이 애매하면 세트 방향
            v = _flip_toward(v, self.set_dir)
        return keep_sheet_up(*v)                       # 위아래는 세트 사진에 놓인 그대로 (뒤집지 않아요)

    def _point_dir(self, model_dir):
        """모양을 못 땄을 때: 인식 모델의 손톱 끝 점 -> 없으면 세트 방향"""
        d = model_dir or self.set_dir
        if self.user_up:                               # 사용자 방향: 위 = 손톱 끝 (기울기만 luna 점대로, 45도 안)
            return (0.0, -1.0) if d is None or not _upright(*d) else _up(d)
        if self.pointed_set and d:                     # 뾰족한 세트: luna 끝 점(뾰족한 끝) 방향 그대로
            return d
        if TIP_SHEET_UP and (d is None or _upright(*d)):     # 세로로 놓인 팁: 사진 위쪽 끝 = 손톱 끝
            d = (0.0, -1.0) if d is None else _up(d)
        return keep_sheet_up(*d) if d else None        # 위아래는 세트 사진에 놓인 그대로 (뒤집지 않아요)

    def _model_dir(self, k):
        """luna 가 인식한 방향: 손톱 뿌리(b) -> 손톱 끝(e). 뿌리가 없으면 중심 -> 끝"""
        x, y = self.pts[k]
        e, b = self.ends[k], self.bases[k]
        o = b if b and e and math.hypot(e[0] - b[0], e[1] - b[1]) > 1 else (x, y)
        return (e[0] - o[0], e[1] - o[1]) if e and math.hypot(e[0] - o[0], e[1] - o[1]) > 1 else None

    # ------------------------------------------------------------------ 팁 후보 하나
    def _cut_by_pose(self, p, v, mine, grow, reach=0.0):
        """reach = 튀어나온 장식 끝까지 거리 (있으면 그만큼 옆으로 넓게)"""
        L = self.L
        deg = math.degrees(math.atan2(v[1], v[0])) + 90.0       # 손톱 끝 방향 -> 위
        src, fsrc = self.turned(deg, p["gx"], p["gy"], mine)
        hw = max(0.5 * p["width"] * 1.35, 0.2 * L, reach * DECOR_PAD) * grow
        hh = max(0.5 * p["length"] * 1.12 + 0.04 * L, 0.58 * L) * grow   # 투명한 끝까지 여유 있게
        t, _ = self.cut(src, fsrc, p["gx"], p["gy"], hw, hh, max(1.5, L * 0.02),
                        inner=(0.5 * p["width"], 0.5 * p["length"]))
        return t

    def _cut_by_points(self, k, model_dir, mine, grow, reach=0.0):
        """② 모양을 못 땄으면: 인식 모델의 손톱 끝 점 -> 없으면 세트 방향으로 세우고, 같은 규칙으로 한 번 더 확인"""
        x, y = self.pts[k]
        L = self.L
        d = self._point_dir(model_dir)
        src, fsrc = self.turned(math.degrees(math.atan2(d[1], d[0])) + 90.0, x, y, mine) if d else (mine, self.faded)
        gaps = [math.hypot(self.pts[j][0] - x, self.pts[j][1] - y) for j in (k - 1, k + 1) if 0 <= j < len(self.pts)]
        hw0 = max(0.30 * L, 0.5 * min(gaps) if gaps else 0.4 * L) * grow
        hw = max(hw0, reach * DECOR_PAD * grow)              # 튀어나온 장식이 있으면 옆으로 장식 끝까지
        # 팁이 있을 법한 상자: 폭은 luna 가 잰 팁 폭 (없으면 예전처럼 옆 팁 간격), 길이는 자르는 범위 배율만큼 여유
        iw_ = 0.55 * float(self.wids[k]) if self.wids[k] else 0.8 * hw0 / grow
        one, seg = self.cut(src, fsrc, x, y, hw, 0.66 * L * grow, max(1.5, L * 0.03), self.bgs[k],
                            inner=(min(iw_, 0.8 * hw0), 0.5 * L * self.grow0))
        if one is None:
            return None
        # 여기 온 건 모양을 믿을 수 없어서예요 -> 뒤집지 않고 기울기만 조금(20도까지) 고쳐요
        #   (튀어나온 3D 파츠 · 옆 글자가 모양에 섞여도 방향이 뒤집히거나 크게 기울지 않게)
        return orient_tip(one, seg, max_turn=10 if model_dir else 20, keep_up=True)

    @staticmethod
    def _upscale(t, luna_len, luna_wid):
        """작으면 키워서 보내요 (장식이 뭉개지지 않게) -> (팁, luna 길이, luna 폭, 배율)"""
        from PIL import Image
        if t.height >= 512:
            return t, luna_len, luna_wid, 1.0
        f = 512 / t.height
        info = dict(t.info)
        t = t.resize((max(1, round(t.width * f)), 512), Image.LANCZOS)
        t.info.update({k: v for k, v in info.items() if k in ("tip_box", "cut_rect")})
        _scale_info(t, f)
        return t, (luna_len * f if luna_len else luna_len), (luna_wid * f if luna_wid else luna_wid), f

    def _clean(self, t, luna_len):
        """tip_clean 으로 팁 둘레를 정리하고, 다시 잘랐으면 자른 가운데 · 자른 상자도 같이 옮겨요 -> (팁, 가운데, 창)"""
        bx_ = t.info.get("tip_box")                 # 자른 가운데 = 팁 가운데 (기준 모양을 놓는 자리 - 자기 모양을 못 믿을 때)
        cut_c = ((bx_[0] + bx_[2]) / 2, (bx_[1] + bx_[3]) / 2) if bx_ else (t.width / 2, t.height / 2)
        cut_r = t.info.get("cut_rect")
        size0 = t.size
        t = tip_clean(t, luna_len, self.shape, self.tlen) if TIP_CLEAN else t
        cr2 = t.info.get("cut_rect")
        if cut_r and cr2 and tuple(cr2) != tuple(cut_r):
            dx, dy = cut_r[0] - cr2[0], cut_r[1] - cr2[1]
            cut_c, cut_r = (cut_c[0] - dx, cut_c[1] - dy), cr2
        elif t.size != size0 and t.info.get("tip_box"):
            b2 = t.info["tip_box"]
            cut_c = ((b2[0] + b2[2]) / 2, (b2[1] + b2[3]) / 2)
        return t, cut_c, cut_r

    def make(self, k, grow=1.0, use_pose=True, decor=None):
        """k번 팁 후보 하나 -> (팁 사진, 인식 모델이 잰 팁 길이(같은 배율)) 또는 None.
        grow = 자르는 범위 배율, use_pose = 팁 모양으로 잰 방향 · 크기를 쓸지 (False = 인식 모델 점 기준)
        decor = 튀어나온 장식 (decor_spill 결과) -> 장식 끝까지 옆으로 넓게 자르고 장식 부분은 흐리지 않아요"""
        args = (grow, use_pose)
        grow = grow * self.grow0
        e, b = self.ends[k], self.bases[k]
        reach = decor["reach"] if decor else 0.0
        mine = self.own_image(k, decor["comp"] if decor else None)
        model_dir = self._model_dir(k)
        p = self.poses[k] if use_pose else None
        v = self._pose_dir(p, model_dir)
        t = self._cut_by_pose(p, v, mine, grow, reach) if v else None
        if t is None:
            t = self._cut_by_points(k, model_dir, mine, grow, reach)
            if t is None:
                return None
        # 인식 모델이 잰 팁 길이 (손톱 끝 점 ~ 뿌리 점, 투명한 끝 포함) - 팁 따기에서 투명한 끝이 빠졌을 때 보충용
        luna_len = math.hypot(e[0] - b[0], e[1] - b[1]) if e and b and not self.no_luna_len else None
        luna_wid = float(self.wids[k]) if self.wids[k] else None    # luna 가 잰 팁 폭 (같은 배율로 같이 키워요)
        t, luna_len, luna_wid, f_ = self._upscale(t, luna_len, luna_wid)
        if decor:     # 팁 사진 안에서 장식 끝까지의 반폭 -> 다시 자를 때 · 표본 틀에서 이만큼 남겨요
            t.info.update(decor_half=reach * DECOR_PAD * f_, decor_ratio=decor["ratio"])
        t, cut_c, cut_r = self._clean(t, luna_len)
        t.info["cut_center"] = cut_c
        t.info["bg_color"] = self.bgs[k]        # 팁 둘레 배경색 (직선으로 잘림 판별)
        t.info["cut_rect"] = cut_r
        t.info["luna_len"] = luna_len
        t.info["luna_wid"] = luna_wid
        t.info["px_per_set"] = f_ * self.img_scale      # 이 팁 사진 픽셀 / 세트 사진 픽셀 (팁 크기를 모두 같게 맞출 때)
        t.info["set_x"] = float(self.pts[k][0]) / max(1.0, self.W)   # 세트 사진 속 가로 위치 (0~1) - luna 디자인 배치와 짝
        t.info.update(make_args=args, made_by=id(self), decor_checked=bool(decor))
        return t, luna_len

    # ------------------------------------------------------------------ 튀어나온 장식
    def _axis(self, k, use_pose=True):
        """k번 팁의 (가운데 x, y, 길이 방향 ux, uy, 길이, 손톱 반폭 또는 None) - 세트 사진 좌표"""
        p = self.poses[k] if use_pose else None
        x, y = (p["gx"], p["gy"]) if p else self.pts[k]
        d = (p["vx"], p["vy"]) if p else (self._model_dir(k) or self.set_dir or (0.0, -1.0))
        n = math.hypot(*d) or 1.0
        body = 0.5 * float(self.wids[k]) if self.wids[k] else None      # luna 가 잰 손톱 폭
        return x, y, d[0] / n, d[1] / n, (p["length"] if p else self.L), body

    def maybe_3d(self, k):
        """luna 세트 확인에서 k번 팁에 캐릭터 · 3D 참이 있다고 했는지 (세트 사진 가로 위치로 짝). luna 결과가 없으면 True"""
        if not self.layouts:
            return True
        sx = float(self.pts[k][0]) / max(1.0, self.W)
        items = min(self.layouts, key=lambda L: abs(L[0] - sx))[1]
        return any(it.get("kind") in DECOR_KINDS for it in items)

    def find_decor(self, k, use_pose=True):
        """k번 팁이 손톱 본체 폭 밖으로 튀어나온 장식(캐릭터 귀 · 리본 고리 등)을 가졌는지 세트 사진에서 재요
        -> decor_spill 결과 (comp 는 k번 팁 구역 상자 좌표) 또는 None"""
        import numpy as np
        x, y, ux, uy, length, body = self._axis(k, use_pose)
        box = self.tbox(*self.pts[k])
        a = self.arr[box[1]:box[3], box[0]:box[2]].astype(np.int16)
        if self.terr[k] is None:
            inside = near = np.ones(a.shape[:2], bool)
        else:                     # 덩어리는 넉넉한 구역에서 따고, 튀어나온 정도는 옆 팁과의 중간선까지만 재요
            inside, near = self.territory(k, box, DECOR_TERR_MARGIN, True), self.territory(k, box, 0.0, True)
        return decor_spill(a, inside, self.bgs[k], x - box[0], y - box[1], ux, uy, length, body, near)

    def decor_recut(self, out):
        """튀어나온 장식이 있는 팁만 장식 끝까지 넓게 다시 잘라요 (out 을 바로 고쳐요).
        다른 사진(원본 · luna 새 위치)에서 자른 팁은 거기서 이미 확인했어요"""
        if not DECOR_SPILL:
            return
        for k, t in enumerate(out):
            if t.info.get("decor_checked") or t.info.get("made_by") != id(self):
                continue
            grow, use_pose = t.info.get("make_args", (1.0, True))
            sp = self.find_decor(k, use_pose) if self.maybe_3d(k) else None   # 무늬 · 색만 있는 팁은 안 재요
            t.info["decor_checked"] = True
            c = self.make(k, grow, use_pose, decor=sp) if sp else None
            if c is None:
                continue
            for kk in ("tip_score", "tip_doubt"):
                if kk in t.info:
                    c[0].info[kk] = t.info[kk]
            print(f"  [튀어나온 장식] {k + 1}번 팁: {'·'.join(sp['sides'])}으로 손톱 폭의 {sp['ratio']:.2f}배까지 "
                  f"장식이 나와 있어요 -> 장식 끝까지 넓게 다시 잘랐어요")
            out[k] = c[0]

    # ------------------------------------------------------------------ 후보 고르기
    def _rerank_one(self, k, c0, s0, med):
        """의심스러운 팁: 자르는 범위 · 기준을 바꾼 후보를 더 만들어 점수로 골라요 -> (후보, 점수)"""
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
        """팁마다 후보를 만들고 점수로 골라요 (리랭커처럼). 첫 후보가 괜찮으면 그대로 - 의심스러울 때만 후보를 더 만들어요"""
        shapes = [tip_check(*c) for c in firsts]
        good = [s["aspect"] for s in shapes if s and s["penalty"] <= 0.5]
        med = sorted(good)[len(good) // 2] if len(good) >= 2 else None
        out = []
        for k, c0 in enumerate(firsts):
            best, best_s = c0, tip_score(shapes[k], med)
            if best_s < TIP_RERANK_OK:
                best, best_s = self._rerank_one(k, c0, best_s, med)
            best[0].info["tip_score"] = best_s
            out.append(best[0])
        return out

    # ------------------------------------------------------------------ ③ luna 다시 확인
    def _drop_shifted(self, fix):
        """luna 가 번호를 하나씩 밀려 읽으면 (옆 세트 팁 · 옆 팁 자리를 돌려줘요) 디자인이 한 칸씩 밀려요
        -> 새 위치가 원래 자리에서 팁 간격의 TIP_VERIFY_MAX_MOVE 넘게 옮겨졌거나 다른 팁 자리에 더 가까우면 안 써요"""
        pts = self.pts
        gaps_ = sorted(math.hypot(pts[j + 1][0] - pts[j][0], pts[j + 1][1] - pts[j][1]) for j in range(len(pts) - 1))
        step_ = gaps_[len(gaps_) // 2] if gaps_ else self.L
        for k in list(fix):
            q = fix[k]["pt"]
            mv = math.hypot(q[0] - pts[k][0], q[1] - pts[k][1])
            near = min((math.hypot(q[0] - pts[j][0], q[1] - pts[j][1]) for j in range(len(pts)) if j != k),
                       default=float("inf"))
            if mv > TIP_VERIFY_MAX_MOVE * step_ or near < mv:
                print(f"  [팁 다시 확인] {k + 1}번 팁: luna 새 위치가 원래 자리에서 팁 간격의 {mv / step_:.2f}배 "
                      f"떨어져 있어요 (옆 팁 자리) -> 안 써요")
                fix.pop(k)
        return fix

    def _ask_luna(self, out, verify, doubt):
        try:
            fix = verify(self.img, self.pts, self.ends, self.bases, self.L, doubt, [out[k] for k in doubt]) or {}
        except Exception as e:
            print(f"  ! 팁 다시 확인(luna) 실패 - 그대로 써요: {type(e).__name__}: {str(e)[:150]}")
            return {}
        return self._drop_shifted(fix) if fix else fix

    def verify_fix(self, out, hints, verify, max_tips):
        """그래도 점수가 낮은 팁은 인식 모델(luna)에 세트 사진 + 잘린 결과를 보여주고 팁 위치를 다시 받아 한 번 더 잘라요
        (out 을 바로 고쳐요)"""
        doubt = [k for k, o in enumerate(out) if o.info.get("tip_score", 0) < TIP_VERIFY_BELOW]
        if not doubt:
            return
        fix = self._ask_luna(out, verify, doubt)
        if not fix:
            return
        p2, e2, b2 = list(self.pts), list(self.ends), list(self.bases)
        for k, f in fix.items():
            p2[k], e2[k], b2[k] = f["pt"], f["end"], f["base"]
        again = tip_crops(self.img, dict(hints, pts=p2, ends=e2, bases=b2, wids=self.wids, refs=self.refs, hi=None),
                          max_tips, template=False)      # 기준 모양 맞추기는 아래에서 한 번만
        if len(again) != len(out):
            return
        for k in fix:
            s_old, s_new = out[k].info.get("tip_score", 0), again[k].info.get("tip_score", 0)
            use = s_new > s_old + 0.1
            print(f"  [팁 다시 확인] {k + 1}번 팁: luna 위치로 다시 자름 점수 {s_old:.2f} -> {s_new:.2f}"
                  + (" (바꿈)" if use else " (그대로)"))
            if use:
                again[k].info["hi_recut_done"] = True   # luna 가 고친 위치로 자른 팁 (hi_detail 이 원래 위치로 덮지 않게)
                out[k] = again[k]

    # ------------------------------------------------------------------ ④ 원본에서 다시 자르기
    def hi_hints(self, hints, s):
        sc = lambda q: None if q is None else (q[0] * s, q[1] * s)
        # set_flipped 는 빼요: 원본에서 다시 자른 팁도 바깥 tip_crops 의 _finish_set 이 한 번만 좌우를 되돌려요
        #   (넣으면 안쪽 tip_crops 에서 한 번, 바깥에서 또 한 번 -> 다시 자른 팁만 디자인이 거울상이 됐어요)
        h_hi = {kk: v for kk, v in hints.items() if kk not in ("hi", "hi_scale", "set_flipped")}
        h_hi.update(pts=[sc(p) for p in self.pts], ends=[sc(p) for p in self.ends], bases=[sc(p) for p in self.bases],
                    wids=[(w or 0) * s for w in self.wids], refs=self.refs, len=self.L * s, no_luna_len=True,
                    img_scale=s, terr_margin=TIP_HI_TERR_MARGIN)
        return h_hi

    def _hi_round(self, hi, h_hi, g, n_out, max_tips, left, best):
        """창 배율 g 로 원본에서 다시 잘라 left 의 팁마다 더 나은 후보를 best 에 모아요. 더 못 하면 False."""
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

    def hi_recut(self, out, hints, max_tips, template):
        """둥글지 않고 직선으로 잘린 팁 -> 올린 원본(고해상도 세트 사진)에서 그 팁만 다시 잘라 모양 · 디자인을 다듬어요
        직선으로 잘렸다 = 팁이 생각보다 커서 자르는 창 밖으로 나갔다 -> 창을 단계적으로 넓히고, luna 길이는 믿지 않아요"""
        hi = (hints or {}).get("hi")
        if hi is None and template:          # 더 큰 원본이 없으면 같은 사진에서 창만 넓혀 다시 잘라요
            hi, hints = self.img, dict(hints or {}, hi_scale=1.0)
        cut_bad = [k for k, o in enumerate(out) if tip_cut_straight(o)] if TIP_HI_RECUT and hi is not None else []
        if not cut_bad:
            return out
        s = float(hints.get("hi_scale") or 1.0)
        h_hi = self.hi_hints(hints, s)
        left, best = list(cut_bad), {}
        for g in TIP_HI_GROWS:
            if not left or not self._hi_round(hi, h_hi, g, len(out), max_tips, left, best):
                break
        for k in cut_bad:
            if k not in best:
                continue
            c, sc_, g, ok_ = best[k]
            print(f"  [원본에서 다시 자르기] {k + 1}번 팁: 직선으로 잘림 -> 원본 {s:.1f}배 해상도 · 창 {g}배로 다시 자름 -> "
                  + ("둥글게 잘림 (바꿈)" if ok_ else "여전히 잘림 (그대로)"))
            if ok_:
                c.info["hi_recut_done"] = True        # 이미 원본에서 넓게 다시 자른 팁 (hi_detail 이 덮지 않게)
                out[k] = c
        return out


    # ------------------------------------------------------------------ ⑤ 모든 팁을 원본 해상도로
    def hi_detail(self, out, hints, max_tips):
        """팁 하나씩 사진을 보통 크기 세트 사진(1024)이 아니라 올린 원본(고해상도 세트 사진)에서 같은 자리로 다시 잘라요.
        작은 팁은 512px 로 키워서 쓰는데, 줄인 사진에서 키우면 큐빅 · 가는 선 · 글자가 뭉개져요 -> 원본 픽셀을 그대로 써요.
        다시 자른 팁이 직선으로 잘렸거나 점수가 TIP_HI_DETAIL_TOL 넘게 낮으면 그 팁은 원래 것을 써요 (out 을 바로 고쳐요).
        hi_recut_done 표시가 있는 팁(원본에서 넓게 다시 잘랐거나 luna 가 위치를 고친 팁)은 건드리지 않아요"""
        hi = (hints or {}).get("hi")
        s = float((hints or {}).get("hi_scale") or 1.0)
        if not TIP_HI_DETAIL or hi is None or s < TIP_HI_DETAIL_MIN_SCALE:
            return out
        try:
            again = tip_crops(hi, self.hi_hints(hints, s), max_tips, template=False)
        except Exception as e:
            print(f"  ! 원본 해상도로 다시 자르기 실패 - 보통 크기로 자른 팁을 써요: {type(e).__name__}: {e}")
            return out
        if len(again) != len(out):
            return out
        used = []
        for k, (old, new) in enumerate(zip(out, again)):
            s_old, s_new = old.info.get("tip_score", 0), new.info.get("tip_score", 0)
            if old.info.get("hi_recut_done") or tip_cut_straight(new) or s_new < s_old - TIP_HI_DETAIL_TOL:
                continue
            out[k] = new
            used.append(k + 1)
        print(f"  [원본 해상도] 팁 {len(used)}/{len(out)}개를 원본 {s:.1f}배 해상도로 다시 잘라 써요"
              + (f" ({', '.join(map(str, used))}번)" if used else ""))
        return out


def _finish_set(out, c, hints, template, measure):
    if (hints or {}).get("set_flipped"):
        out = unmirror_tips(out)
    out = out if c.user_up else point_tips_up(out)     # 사용자 방향을 정했으면 뒤집지 않아요
    if template and NAIL_REF_USE:
        out = apply_tip_shape(out, c.refs, c.shape, (hints or {}).get("ref_pick"), measure)
    if template and TIP_SAME_SIZE:      # 세트의 팁 5개를 가장 큰 팁 크기 기준으로 같은 크기 · 같은 배율로
        out = same_size_tips(out)
    return out


def tip_crops(img, hints, max_tips=5, verify=None, template=True, measure=None):
    """세트 사진 + 팁 중심점들 -> 팁 하나씩 분리한 사진 목록 [1번=엄지, 2번=검지, 3번=중지, 4번=약지, 5번=새끼].
    - 방향 통일 (tip_pose): 팁의 긴 쪽 = 손톱 길이 방향(손톱 끝 <-> 손톱 뿌리) -> 세로로 세우고,
      세로로 놓인 팁(TIP_SHEET_UP)은 세트 사진의 위쪽 끝 = 손톱 끝 -> 위 (뒤집지 않고 기울기만 팁 모양대로)
      가로로 누운 팁만 4개 면 중 폭이 가장 좁은 면 = 손톱 끝 -> 위. 팁 모양에서 직접 재요
      ① 팁 중심 둘레(원)에서 팁 모양을 따서 긴 축 · 좁은 끝을 재고 ② 원본 세트 사진을 그 각도로 돌려 다시 잘라요
      양 끝 폭이 거의 같아 좁은 끝이 애매한 팁은 같은 세트에서 좁은 끝이 확실한 팁들의 방향을 따라요
      (확실한 팁이 없으면 인식 모델의 손톱 끝 점(ends))
      모양을 못 딴 팁(옆 팁과 붙어 있음 등)은 인식 모델의 손톱 끝 점 -> 없으면 세트의 방향으로 세워요
    - 디자인 픽셀은 바꾸지 않아요: 돌리기 · 자르기 · 크기 키우기만 (색 보정 · 덧칠 없음)
    - 순서: 사진에 보이는 그대로 왼쪽 -> 오른쪽(세로줄이면 위 -> 아래) = 엄지 -> 새끼. 순서는 바꾸지 않아요
    - 팁 하나만 또렷하게 남기고 둘레(옆 팁 · 판)는 부드럽게 하얗게 해요 (세트 사진과 같은 느낌, 투명 부분 손보기는 없음)
    verify: 점수가 낮은 팁을 인식 모델(luna)에 다시 확인받는 함수 (OpenAIModel.verify_tips). None 이면 안 해요.
    못 자르면 []."""
    c = _Cropper(img, hints, max_tips)
    if not c.ok:
        return []
    firsts = [c.make(k) for k in range(len(c.pts))]
    if any(x is None for x in firsts):
        return []
    if not TIP_RERANK:
        out = [x[0] for x in firsts]
        c.decor_recut(out)
        return _finish_set(out, c, hints, template, measure)
    out = c.rerank(firsts)
    if verify and TIP_VERIFY:
        c.verify_fix(out, hints, verify, max_tips)
    c.decor_recut(out)          # 손톱 밖으로 튀어나온 장식이 있는 팁만 장식까지 넓게 다시
    out = c.hi_recut(out, hints, max_tips, template)
    out = c.hi_detail(out, hints, max_tips)
    return _finish_set(out, c, hints, template, measure)


TIP_POINT_UP = True           # 끝이 뾰족한 팁은 뾰족한 끝 = 손톱 끝 (세트 사진에 거꾸로 놓였어도 '사진 위 = 손톱 끝' 규칙보다 먼저)

TIP_POINT_RATIO = 1.6         # 양 끝 폭이 이 배 넘게 차이 나면 '뾰족한 팁'

TIP_POINT_WEAK = 1.3          # 세트 대부분이 거꾸로였을 때 같이 돌리는 덜 뾰족한 팁의 최소 폭 차이


def _tip_end_widths(t):
    """잘라 세운 팁 -> (위 끝 폭, 아래 끝 폭) (팁 모양 마스크로) 또는 None."""
    import numpy as np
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
    import numpy as np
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


TIP_UNMIRROR = True           # '손톱 끝 = 아래' 세트(상하 거울 뒤집기)의 팁은 좌우도 되돌려요 = 팁마다 180도 돌리기
                              #   상하 거울만 하면 디자인이 좌우 거울상이 돼요 (한쪽에 치우친 비즈 · 별 · 십자가 · 글자가 반대쪽으로)
                              #   팁 순서(왼쪽부터 엄지)는 세트 사진 그대로예요


def _mirror_lr(t):
    """팁 사진을 좌우 거울 뒤집기 (팁 모양 · 상자 · 지우기 전 사진도 같이)."""
    import numpy as np
    from PIL import ImageOps
    out = ImageOps.mirror(t)
    out.info.update({k: v for k, v in t.info.items() if k not in ("tip_mask", "tip_box", "tip_raw")})
    w = t.size[0]
    if t.info.get("tip_mask") is not None:
        out.info["tip_mask"] = np.ascontiguousarray(t.info["tip_mask"][:, ::-1])
    for k in ("tip_box", "cut_rect"):
        if t.info.get(k):
            x0, y0, x1, y1 = t.info[k]
            out.info[k] = (w - x1, y0, w - x0, y1)
    if t.info.get("tip_raw") is not None:
        out.info["tip_raw"] = ImageOps.mirror(t.info["tip_raw"])
    if t.info.get("cut_center"):
        out.info["cut_center"] = (w - t.info["cut_center"][0], t.info["cut_center"][1])
    return out


def unmirror_tips(tips):
    """상하 거울 뒤집은 세트에서 자른 팁 -> 좌우도 되돌려 디자인을 원래대로 (팁마다 180도 돌린 것과 같아요)."""
    if not TIP_UNMIRROR or not tips:
        return tips
    print(f"  [손톱 끝 = 아래] 팁 {len(tips)}개를 좌우도 되돌려요 (상하 거울만 하면 디자인이 거울상이 돼요)")
    return [_mirror_lr(t) if t is not None else t for t in tips]


def point_tips_up(tips):
    """뾰족한 팁은 뾰족한 끝이 위(= 손톱 끝)로 오게 돌려요. 세트의 뾰족한 팁 대부분이 거꾸로였으면
    (세트를 거꾸로 놓고 찍음) 덜 뾰족한 팁도 좁은 끝이 아래면 같이 돌려요."""
    if not TIP_POINT_UP or not tips:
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


TIP_HI_RECUT = True           # (다시 켬 · 측정만) 직선으로 잘린 팁은 원본에서 넓게 다시 잘라요 - 배경은 지우지 않아요 | 원래: 직선으로 잘린 팁은 올린 원본(고해상도)에서 그 팁만 다시 잘라요

TIP_HI_DETAIL = True          # 모든 팁을 올린 원본(고해상도)에서 같은 자리로 다시 잘라 써요 (디자인 인식 · 생성에 원본 픽셀을 그대로)
                              #   False = 예전처럼 보통 크기 세트 사진(1024)에서 자른 팁을 키워서 써요

TIP_HI_DETAIL_MIN_SCALE = 1.2 # 원본이 세트 사진보다 이 배 이상 클 때만 (원본이 작으면 다시 잘라도 얻는 게 없어요)

TIP_HI_DETAIL_TOL = 0.05      # 원본에서 자른 팁 점수가 원래 점수보다 이만큼 넘게 낮으면 원래 팁을 써요

TIP_HI_GROWS = (1.3, 1.6)     # 원본에서 다시 자를 때 자르는 범위 배율 - 차례로 넓혀 봐요 (팁이 창 밖으로 나가 직선으로 잘리지 않게)

TIP_HI_TERR_MARGIN = 0.10     # 원본에서 다시 자를 때 옆 팁과의 경계를 팁 길이의 이만큼 넉넉히 (경계 직선에 잘리지 않게)


def tip_reclean(t, shape=None, tlen=None):
    """잘라 세운 팁 -> 팁 색 픽셀(둘레 배경 · 흐린 배경과 다른 곳)의 가운데 덩어리로 '팁 상자'를 다시 잡고 둘레를 다시 지운 팁.
    원본에서 넓게 다시 자른 팁에 써요 (넓은 창에서는 처음 상자가 너무 커서 배경까지 팁으로 따요). 못 하면 t 그대로."""
    import cv2
    import numpy as np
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
    if TIP_MEASURE_ONLY:          # 마지막에 팁이 가운데 오게 다시 자르기 (배경은 그대로)
        out = measure_recrop(out, out.info["tip_mask"], out.info["tip_box"], shape)
    return out
