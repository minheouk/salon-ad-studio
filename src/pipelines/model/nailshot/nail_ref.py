"""nail_ref 표본 모양으로 팁 다시 따기."""
import math
import os

from nailshot.config import NAIL_REF_DIR, TIP_BG_COLOR
from nailshot.images import _label_font
from nailshot.tip_decor import DECOR_PAD, decor_in_tip
from nailshot.tip_clean import (
    TIP_CUT_COLOR_DIFF,
    TIP_TEMPLATE_MIN_SCORE,
    _mask_box,
    _shape_field,
    tip_check,
    tip_cut_straight,
    tip_score,
)

TIP_LUNA_AXIS = True          # 팁마다 luna 가 손톱 끝 · 뿌리 · 폭을 재서 그 축대로 돌려 nail_ref 표본 틀에 똑바로 넣어요 (세트당 1번 호출)

NAIL_REF_USE = True            # 팁 모양은 nail_ref 폴더의 표본만 써요: 세트마다 표본 하나를 골라 엄지 ~ 새끼 팁을 모두 그 표본 모양으로 따요

NAIL_REF_THUMB_SCALE = True    # 엄지 기준 배율 하나로 5개 모두 (팁마다 따로 키우거나 좌우로 늘리지 않음). False = 팁마다 표본 틀에 꼭 맞게

NAIL_REF_FREE_EDGE = "bottom" # 표본 사진에서 손톱 끝(free edge)이 있는 쪽 ("bottom" = 아래 -> 위로 뒤집어 써요)

NAIL_REF_MAX_TILT = 30.0      # 팁 기울기를 이 각도(도)까지만 맞춰요

NAIL_REF_MIN_HEIGHT = 512     # 표본이 이보다 작으면(예: 33x97) 모양 · 비율 그대로 이 높이까지만 확대 (팁 디자인이 뭉개지지 않게)

NAIL_REF_KEEP_RATIO = True    # 팁을 표본에 넣을 때 길이 · 폭 비율 그대로 (디자인을 억지로 늘리지 않아요). False = 표본 상자에 꽉 차게 늘려요

NAIL_REF_FILL = True          # 표본 안인데 팁이 없는 곳(배경 · 옆 팁)을 팁의 바탕색으로 자연스럽게 메워요

NAIL_REF_PICK_MARGIN = 0.08   # luna 가 고른 표본이 프로그램 비교 1등보다 이만큼 넘게 덜 닮았으면 프로그램 비교를 따라요

NAIL_REF_PAD = 0.04           # 표본 틀 둘레 여백 (표본 높이 대비)

NAIL_REF_ONLY = True          # 세트 확인(luna)의 팁 모양 · 길이를 nail_ref 표본 중 하나로만 정해요 (파일 이름 '번호-모양-길이.png', 예: 03-round-medium)

_NAIL_REFS = None

_NAIL_REF_SHAPES = ("pointed", "square", "coffin", "round")

_NAIL_REF_LENGTHS = ("short", "medium", "long")


def nail_ref_label(name):
    """표본 파일 이름 '03-round-medium' -> ("round", "medium"). 모양 · 길이를 못 읽으면 (None, None)."""
    parts = str(name).lower().replace("_", "-").split("-")
    shape = next((p for p in parts if p in _NAIL_REF_SHAPES), None)
    length = next((p for p in parts if p in _NAIL_REF_LENGTHS), None)
    return shape, length


def snap_nail_ref(shape, length, pick=0):
    """luna 가 고른 표본 번호(1부터) / 모양 · 길이 -> nail_ref 표본 하나 (번호, 이름, 모양, 길이). 표본이 없으면 None.
    번호가 맞으면 그 표본, 아니면 모양이 같은 것 > 길이가 같은(가까운) 것 순으로 골라요."""
    refs = [(i + 1, n) + nail_ref_label(n) for i, (n, _) in enumerate(load_nail_refs())]
    refs = [r for r in refs if r[2] and r[3]]
    if not refs:
        return None
    for r in refs:
        if r[0] == int(pick or 0):
            return r
    li = lambda v: _NAIL_REF_LENGTHS.index(v) if v in _NAIL_REF_LENGTHS else 1
    return max(refs, key=lambda r: ((r[2] == shape) * 10 - abs(li(r[3]) - li(length)), -r[0]))


def load_nail_refs():
    """nail_ref 폴더의 표본(투명 배경 PNG) -> [(이름, 팁 모양 bool 배열 - 상자에 꼭 맞게, 손톱 끝 = 위)]. 한 번만 읽어요."""
    global _NAIL_REFS
    if _NAIL_REFS is not None:
        return _NAIL_REFS
    import glob

    import cv2
    import numpy as np
    from PIL import Image
    refs = []
    for p in sorted(glob.glob(os.path.join(NAIL_REF_DIR, "*.png"))):
        try:
            im = Image.open(p)
            if im.mode in ("RGBA", "LA") or "transparency" in im.info:
                a = np.asarray(im.convert("RGBA"))[..., 3]       # 투명 배경 PNG: 불투명한 곳 = 팁
            else:
                a = np.asarray(im.convert("L"))                  # 흑백 마스크: 흰색 = 팁, 검정 = 배경
        except Exception as e:
            print(f"  ! nail_ref 표본을 못 읽었어요: {os.path.basename(p)} ({e})")
            continue
        m = (a >= 128).astype(np.uint8)
        n, lab, st, _ = cv2.connectedComponentsWithStats(m)
        if n < 2:
            continue
        big = 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA]))
        mk = (lab == big).astype(np.uint8)
        fl = np.pad(mk, 1)                                        # 속 채우기 (반사광 등으로 구멍이 있어도)
        cv2.floodFill(fl, np.zeros((fl.shape[0] + 2, fl.shape[1] + 2), np.uint8), (0, 0), 1)
        mk = np.maximum(mk, 1 - fl[1:-1, 1:-1])
        ys, xs = np.nonzero(mk)
        mk = mk[ys.min():ys.max() + 1, xs.min():xs.max() + 1] > 0
        if NAIL_REF_FREE_EDGE == "bottom":
            mk = mk[::-1]
        refs.append((os.path.splitext(os.path.basename(p))[0], np.ascontiguousarray(mk)))
    _NAIL_REFS = refs
    print(f"  (nail_ref 표본 {len(refs)}개: {', '.join(n for n, _ in refs)})")
    return refs


def _norm_mask(m, size=(64, 128)):
    import cv2
    import numpy as np
    b = _mask_box(np.asarray(m, np.uint8))
    if not b:
        return None
    c = np.asarray(m, np.uint8)[b[1]:b[3], b[0]:b[2]] * 255
    return cv2.resize(c, size, interpolation=cv2.INTER_AREA) >= 128


def _iou(a, b):
    return float((a & b).sum()) / max(1.0, float((a | b).sum()))


def _mask_frame(mk):
    """팁 모양 -> (가운데 x, y, 기울기(도, + = 위쪽이 오른쪽으로), 길이, 폭) - 긴 축 기준. 못 재면 None."""
    import math

    import numpy as np
    ys, xs = np.nonzero(mk)
    if len(xs) < 50:
        return None
    pts = np.stack([xs, ys], 1).astype(np.float64)
    mu = pts.mean(0)
    w_, v_ = np.linalg.eigh(np.cov((pts - mu).T))
    ux, uy = v_[:, int(np.argmax(w_))]
    if uy > 0:
        ux, uy = -ux, -uy                                         # 위쪽(손톱 끝)을 향하게
    tilt = math.degrees(math.atan2(ux, -uy))
    if abs(tilt) > NAIL_REF_MAX_TILT:                             # 긴 축이 이상하면 세운 그대로
        ux, uy, tilt = 0.0, -1.0, 0.0
    px, py = -uy, ux                                              # 폭 방향
    a = (pts - mu) @ np.array([ux, uy])
    b = (pts - mu) @ np.array([px, py])
    ca, cb = (a.max() + a.min()) / 2, (b.max() + b.min()) / 2
    cx, cy = mu + ca * np.array([ux, uy]) + cb * np.array([px, py])
    return float(cx), float(cy), tilt, float(a.max() - a.min() + 1), float(b.max() - b.min() + 1)


def pick_nail_ref(tips, good, shape=None):
    """세트의 팁들 -> (쓸 표본 번호, 로그). 믿을 만한 팁 모양들과 가장 닮은 표본 (좌우 · 상하 늘린 뒤 겹침),
    luna 가 본 팁 모양(shape)이 있으면 그 모양과 닮은 정도도 조금 더해요."""
    import numpy as np
    refs = load_nail_refs()
    rn = [_norm_mask(m) for _, m in refs]
    owns = [_norm_mask(tips[k].info["tip_mask"] > 0) for k in good]
    owns = [o for o in owns if o is not None]
    proto = None
    if shape:
        yy, xx = np.mgrid[0:128, 0:64]
        proto = _shape_field(shape, (xx + 0.5 - 32) / 32, (yy + 0.5 - 64) / 64) <= 1.0
    best, best_s, log, scores = 0, -1.0, [], []
    for i, r in enumerate(rn):
        s = (sum(_iou(r, o) for o in owns) / len(owns)) if owns else 0.0
        if proto is not None:
            s += 0.25 * _iou(r, proto)
        log.append(f"{refs[i][0]} {s:.2f}")
        scores.append(s)
        if s > best_s:
            best, best_s = i, s
    pick_nail_ref.last = (scores, len(owns))
    return best, log


def _tight_tip_mask(t):
    """팁 모양 마스크 중 실제 팁 색인 부분만 (불투명한 팁이면 마스크 가장자리의 배경 테두리를 빼요).
    팁 색이 마스크의 85% 미만이면(투명한 팁 등) 마스크 그대로."""
    import cv2
    import numpy as np
    mk, bg = t.info.get("tip_mask"), t.info.get("bg_color")
    if mk is None:
        return None
    m = mk > 0
    raw = t.info.get("tip_raw")
    raw = raw if raw is not None else t
    if bg is None or raw.size[::-1] != m.shape:
        return m
    a = np.asarray(raw.convert("RGB")).astype(np.int16)
    bgv = np.array(bg, np.float32)
    refs_ = np.stack([bgv, 0.15 * bgv + 0.85 * 245.0, np.full(3, 245.0, np.float32)]).astype(np.int16)
    dist = np.min(np.stack([np.abs(a - r_).sum(axis=2) for r_ in refs_]), axis=0)
    fg = (dist > TIP_CUT_COLOR_DIFF) & m
    fg = cv2.morphologyEx(fg.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)) > 0
    if fg.sum() < 0.6 * m.sum():
        return m
    n, lab, st, _ = cv2.connectedComponentsWithStats(fg.astype(np.uint8))
    if n < 2:
        return m
    c = 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA]))
    comp = lab == c
    return comp if comp.sum() >= 0.85 * fg.sum() * 0.9 else m


def nail_ref_sheet():
    """nail_ref 표본들을 왼쪽부터 나란히 + 아래에 1, 2, 3 ... 번호 -> luna 에 보여줄 한 장 (팁 모양 비교용). 표본이 없으면 None."""
    import numpy as np
    from PIL import Image, ImageDraw
    refs = load_nail_refs()
    if not refs:
        return None
    H = 300
    cells = []
    for _, m in refs:
        w = max(20, int(round(H * m.shape[1] / m.shape[0])))
        sil = Image.fromarray((~m).astype(np.uint8) * 255).resize((w, H))        # 표본 모양 실루엣 (검정 = 팁)
        cells.append(sil.convert("RGB"))
    gap, lab = 40, 50
    W = sum(c.width for c in cells) + gap * (len(cells) + 1)
    out = Image.new("RGB", (W, H + lab + gap), "white")
    d = ImageDraw.Draw(out)
    font = _label_font(34)
    x = gap
    for i, c in enumerate(cells):
        out.paste(c, (x, gap // 2))
        d.text((x + c.width / 2, H + gap // 2 + lab / 2), str(i + 1), fill="black", font=font, anchor="mm")
        x += c.width + gap
    return out


def tip_axis_frames(raws, res):
    """luna 가 잰 팁마다 {k: {"free_edge": (x, y) px, "base": (x, y) px, "width": px}} -> {k: (cx, cy, tilt, 길이, 폭)}.
    세트의 위아래(손톱 끝 = 위)는 이미 통일했으니, luna 축이 아래를 향하면 축만 쓰고 방향은 위로 둬요 (세트 안에서 팁마다 뒤집지 않게)."""
    import math
    out = {}
    for k, r in res.items():
        if k >= len(raws):
            continue
        W, H = raws[k].size
        (ex, ey), (bx, by), wd = r["free_edge"], r["base"], r["width"]
        dx, dy = ex - bx, ey - by
        ln = math.hypot(dx, dy)
        if ln < 0.25 * H or wd < 0.05 * W or wd > 1.2 * W:
            continue                                          # 엉뚱한 값
        if dy > 0:
            dx, dy = -dx, -dy
        tilt = math.degrees(math.atan2(dx, -dy))
        if abs(tilt) > 60:
            continue
        out[k] = ((ex + bx) / 2, (ey + by) / 2, tilt, ln, wd)
    return out


def _fill_sample_gaps(warped, t, M, frame, canvas_mask, keep=None):
    """표본 틀 안인데 팁이 없는 곳(배경 · 옆 팁이 보이는 곳)을 팁 자신의 바탕색으로 자연스럽게 이어 칠해요.
    팁 자리 = 팁 색 부분(_tight_tip_mask) ∩ 팁 축 상자(옆 팁 제외) -> 같은 변환으로 옮긴 곳. 그 밖은 모두 메워요."""
    import cv2
    import numpy as np
    OH, OW = canvas_mask.shape
    raw = t.info.get("tip_raw")
    raw = raw if raw is not None else t
    W, H = raw.size
    cx, cy, tilt, ln, wd = frame
    box = np.zeros((H, W), np.uint8)                         # 팁 축 상자 (옆 팁 · 배경 빼기용, 조금 여유)
    rect = ((float(cx), float(cy)), (float(wd) * 1.04, float(ln) * 1.04), float(tilt))
    cv2.fillPoly(box, [np.int32(np.round(cv2.boxPoints(rect)))], 1)
    tm = _tight_tip_mask(t)
    if tm is not None and tm.shape == (H, W) and (tm & (box > 0)).sum() > 0.3 * box.sum():
        tipm = (tm & (box > 0)).astype(np.uint8)
    else:                                                    # 팁 모양을 못 믿으면 축 상자 안 타원
        tipm = np.zeros((H, W), np.uint8)
        cv2.ellipse(tipm, rect, 1, -1)
    wm = cv2.warpAffine(tipm * 255, M, (OW, OH), flags=cv2.INTER_NEAREST, borderValue=0)
    ek = max(3, int(round(OW / 90)) | 1)                     # 팁 가장자리(배경과 섞인 밝은 테두리)도 메워서 경계 자국이 없게
    wm = cv2.erode(wm, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (ek, ek)))
    if keep is not None:                                     # 3D 장식 · 파츠 자리는 메우지 않아요 (지우지 않게)
        wm = np.maximum(wm, keep)
    hole = (canvas_mask > 0) & (wm == 0)
    if not hole.any() or (wm > 0).sum() < 0.2 * (canvas_mask > 0).sum():
        return warped
    # 큰 사진은 줄여서 메우고(빠르게) 다시 키워 구멍에만 써요
    f = min(1.0, 512.0 / max(OW, OH))
    sw, sh = max(8, int(OW * f)), max(8, int(OH * f))
    small = cv2.resize(warped, (sw, sh), interpolation=cv2.INTER_AREA)
    unk = cv2.resize((wm == 0).astype(np.uint8) * 255, (sw, sh), interpolation=cv2.INTER_NEAREST)
    filled = cv2.inpaint(np.ascontiguousarray(small), unk, max(3, int(sw / 12)), cv2.INPAINT_TELEA)
    big = cv2.resize(filled, (OW, OH), interpolation=cv2.INTER_CUBIC)
    big = cv2.GaussianBlur(big, (0, 0), max(1.0, OW / 300.0))
    out = warped.copy()
    out[hole] = big[hole]
    return out


NAIL_REF_BODY_WIDTH = True    # 엄지 배율은 손톱 본체 폭으로 (줄마다 잰 폭의 가운데 값 -> 옆으로 튀어나온 3D 장식은 빼고)

NAIL_REF_KEEP_DECOR = True    # 팁 밖으로 튀어나온 3D 장식도 지우지 않고 그대로 (표본 틀 밖이어도 보여요)

NAIL_REF_FIT_SHORT = True     # 팁이 표본보다 짧으면(길이/폭이 표본의 90% 미만) 표본 길이를 실제 팁 길이에 맞춰 줄여요


                              #   (모양 · 폭은 그대로, 세로만) -> 뿌리 쪽을 가짜 회색으로 채우지 않아요 (짧은 오벌 팁)
NAIL_REF_FIT_MIN_RATIO = 1.3  # 표본 길이 맞추기: 이보다 짧게(길이/폭) 잰 건 잘못 잰 것으로 보고 안 줄여요 (정사각형 표본 방지)

NAIL_REF_FIT_MAX_CUT = 0.7    # 표본 길이는 원래의 70% 까지만 줄여요

TIP_CUT_HINT = 0.20           # 팁이 이만큼(20%) 이상 잘렸거나 빈 곳이면 로그에 잘림 표시 (프롬프트에는 안 써요)

NAIL_REF_ALIGN_TOP = True     # 팁이 표본보다 짧으면 손톱 끝을 표본의 손톱 끝(위)에 맞춰요 (빈 곳은 뿌리 쪽에만 -> 방향 단서 유지)


def _body_width(t, frame):
    """팁 사진 + (cx, cy, tilt, 길이, 폭) -> 손톱 본체 폭(px). 팁 축을 세로로 돌려 가운데 60% 구간의 줄마다 폭을 재고
    가운데 값을 써요 (옆으로 튀어나온 장식은 몇 줄에만 있어서 빠져요). 못 재면 None."""
    import cv2
    import numpy as np
    cx, cy, tilt, ln, wd = frame
    m = _tight_tip_mask(t)
    if m is None:
        mk = t.info.get("tip_mask")
        m = (mk > 0) if mk is not None else None
    if m is None or m.sum() < 50:
        return None
    R = cv2.getRotationMatrix2D((float(cx), float(cy)), float(tilt), 1.0)
    r = cv2.warpAffine(m.astype(np.uint8), R, (m.shape[1], m.shape[0]), flags=cv2.INTER_NEAREST) > 0
    y0, y1 = int(max(0, cy - 0.3 * ln)), int(min(r.shape[0], cy + 0.3 * ln))
    x0, x1 = int(max(0, cx - wd)), int(min(r.shape[1], cx + wd))
    rows = [int(r[y, x0:x1].sum()) for y in range(y0, y1)]
    rows = [v for v in rows if v > 0]
    if len(rows) < 5:
        return None
    w = float(np.median(rows))
    return w if 0.4 * wd <= w <= wd else None


def _decor_mask(t, M, frame, OW, OH):
    """팁을 딴 모양(장식 포함) 중 팁 둘레(폭 1.6배 · 길이 1.15배 상자, 옆 팁 제외) -> 표본 캔버스로 옮긴 마스크 (uint8 0/255)."""
    import cv2
    import numpy as np
    mk = t.info.get("tip_mask")
    if mk is None:
        return None
    raw = t.info.get("tip_raw")
    raw = raw if raw is not None else t
    W, H = raw.size
    if mk.shape != (H, W):
        return None
    cx, cy, tilt, ln, wd = frame
    box = np.zeros((H, W), np.uint8)
    cv2.fillPoly(box, [np.int32(np.round(cv2.boxPoints(((float(cx), float(cy)), (float(wd) * 1.6, float(ln) * 1.15),
                                                         float(tilt)))))], 1)
    m = ((mk > 0) & (box > 0)).astype(np.uint8) * 255
    tm = _tight_tip_mask(t)
    if tm is not None and tm.shape == (H, W):
        m = np.maximum(m, ((tm > 0) & (box > 0)).astype(np.uint8) * 255)
    half, bg = t.info.get("decor_half"), t.info.get("bg_color")
    if half and bg is not None:     # 손톱 밖으로 튀어나온 장식(귀 · 리본 고리 등): 장식 끝까지 넓은 상자 안의 장식 덩어리
        wide = np.zeros((H, W), np.uint8)
        cv2.fillPoly(wide, [np.int32(np.round(cv2.boxPoints(((float(cx), float(cy)),
                                                             (max(float(wd) * 1.6, 2.1 * float(half)), float(ln) * 1.15),
                                                             float(tilt)))))], 1)
        m = np.maximum(m, decor_in_tip(raw, m, bg, wide > 0))
    return cv2.warpAffine(m, M, (OW, OH), flags=cv2.INTER_NEAREST, borderValue=0)


def _cut_ratio(t, M, frame, canvas_mask, decor=None, own=None):
    """표본 틀로 옮긴 팁이 얼마나 잘렸나 -> (비율 0~1, 이유).
    ① 틀 밖으로 나가 지워진 팁 부분 (남기는 3D 장식 제외)  ② 틀 안인데 팁이 없어 메운 곳  ③ luna 길이보다 짧게 딴 길이
    중 가장 큰 값. 못 재면 (0, "")."""
    import cv2
    import numpy as np
    try:
        raw = t.info.get("tip_raw")
        raw = raw if raw is not None else t
        W, H = raw.size
        OH, OW = canvas_mask.shape
        cx, cy, tilt, ln, wd = frame
        rect = ((float(cx), float(cy)), (float(wd) * 1.04, float(ln) * 1.04), float(tilt))
        box = np.zeros((H, W), np.uint8)
        cv2.fillPoly(box, [np.int32(np.round(cv2.boxPoints(rect)))], 1)
        tm = _tight_tip_mask(t)
        mk = t.info.get("tip_mask")
        src = tm if tm is not None and tm.shape == (H, W) else ((mk > 0) if mk is not None and mk.shape == (H, W) else None)
        res = []
        if src is not None:
            tipm = (src & (box > 0)).astype(np.uint8) * 255
            wm = cv2.warpAffine(tipm, M, (OW, OH), flags=cv2.INTER_NEAREST, borderValue=0) > 0
            inside = canvas_mask > 0
            keep = (decor > 0) if decor is not None else np.zeros_like(inside)
            ins_own = inside
            if own is not None:                      # 빈 곳은 이 팁 자기 크기 자리 안에서만 (엄지보다 작은 손가락은 원래 덜 채워요)
                x0, y0, x1, y1 = [int(round(v)) for v in own]
                r_ = np.zeros_like(inside)
                r_[max(0, y0):max(0, y1), max(0, x0):max(0, x1)] = True
                ins_own = inside & r_
            if wm.sum() > 50:
                res.append(((wm & ~inside & ~keep).sum() / wm.sum(), "틀 밖으로 지워짐"))
            if ins_own.sum() > 50:
                ek = max(3, int(round(OW / 90)) | 1)
                wm2 = cv2.dilate(wm.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (ek, ek))) > 0
                res.append(((ins_own & ~wm2).sum() / ins_own.sum(), "틀 안 빈 곳(팁이 덜 따짐)"))
        ll = t.info.get("luna_len")
        if ll and ln and ll > ln:
            res.append((1.0 - ln / ll, "luna 길이보다 짧게 땀"))
        if not res:
            return 0.0, ""
        v, why = max(res)
        return float(max(0.0, min(1.0, v))), why
    except Exception:
        return 0.0, ""


def _choose_ref(tips, good, shape, pick, n_refs):
    """세트마다 표본 하나: 믿을 만한 팁 모양들 · luna 팁 모양과 가장 닮은 것 (luna 가 고른 표본이 먼저) -> (번호, 로그)"""
    ri, log = pick_nail_ref(tips, good, shape)
    if not (pick and 1 <= int(pick) <= n_refs):
        return ri, log
    sc, n_own = getattr(pick_nail_ref, "last", ([], 0))
    lp = int(pick) - 1
    if NAIL_REF_ONLY:                                         # 세트 확인에서 정한 표본 그대로 (세트 이름과 같게)
        return lp, [f"세트 확인에서 고른 {lp + 1}번 (프로그램 비교: " + ", ".join(log) + ")"]
    if n_own >= 2 and sc and sc[ri] - sc[lp] > NAIL_REF_PICK_MARGIN:
        # luna 가 고른 표본이 실제로 딴 팁 모양들과 많이 달라요 (예: 뾰족한 팁인데 넓은 타원) -> 프로그램 비교로
        return ri, [f"luna 선택 {lp + 1}번은 팁 모양과 많이 달라서 프로그램 비교로 {ri + 1}번 (" + ", ".join(log) + ")"]
    return lp, [f"luna 선택 {lp + 1}번 (프로그램 비교: " + ", ".join(log) + ")"]


def _tip_raw(t):
    raw = t.info.get("tip_raw")
    return raw if raw is not None else t.convert("RGB")


def _luna_axes(tips, measure):
    """luna 가 팁마다 손톱 끝 · 뿌리 · 폭을 재요 -> 그 축이 프로그램이 딴 모양보다 먼저"""
    if not (measure and TIP_LUNA_AXIS):
        return {}
    try:
        raws = [_tip_raw(t) for t in tips]
        return tip_axis_frames(raws, measure(raws) or {})
    except Exception as e:
        print(f"  ! luna 팁 축 재기 실패 - 프로그램이 딴 모양으로: {type(e).__name__}: {str(e)[:150]}")
        return {}


def _ref_mask(rmask):
    """표본 마스크 -> (틀 마스크 0/255, 폭, 높이). 아주 작은 표본만 그대로의 비율로 확대 (모양 그대로)"""
    import cv2
    import numpy as np
    up = max(1.0, NAIL_REF_MIN_HEIGHT / rmask.shape[0])
    mh, mw = int(round(rmask.shape[0] * up)), int(round(rmask.shape[1] * up))
    if up <= 1:
        return rmask.astype(np.uint8) * 255, mw, mh
    # 작은 표본: 모양 그대로 부드럽게 확대 (계단처럼 깨지지 않게 - 확대 후 살짝 흐려 다시 경계)
    m_ = cv2.resize(rmask.astype(np.float32), (mw, mh), interpolation=cv2.INTER_CUBIC)
    m_ = cv2.GaussianBlur(m_, (0, 0), max(1.0, 1.3 * up))
    return ((m_ >= 0.5) * 255).astype(np.uint8), mw, mh


def _ref_canvas(m_, mw, mh, padx=None):
    """표본 틀(마스크 m_, mw x mh) -> 둘레 여백을 둔 캔버스 {pad, px, OW, OH, mask, soft, mw, mh}
    padx = 옆 여백 (튀어나온 장식이 있으면 넓게. 없으면 위아래와 같은 pad)"""
    from types import SimpleNamespace

    import cv2
    import numpy as np
    pad = int(round(NAIL_REF_PAD * mh))
    px = max(pad, int(padx or 0))
    OW, OH = mw + 2 * px, mh + 2 * pad
    mask = np.zeros((OH, OW), np.uint8)
    mask[pad:pad + mh, px:px + mw] = (m_ >= 128) * 255
    soft = cv2.GaussianBlur(mask, (0, 0), max(1.0, OW / 400.0))
    return SimpleNamespace(pad=pad, px=px, OW=OW, OH=OH, mask=mask, soft=soft, mw=mw, mh=mh, m=m_)


def _decor_canvas(tips, fr, cv):
    """튀어나온 장식이 있는 팁이 있으면 캔버스를 옆으로 넓혀요 (장식 끝이 캔버스 밖으로 나가 잘리지 않게)"""
    rs = [t.info.get("decor_ratio") or t.info["decor_half"] / max(1.0, 0.5 * fr[k][1][4])   # 손톱 본체 폭 대비 배수
          for k, t in enumerate(tips) if t.info.get("decor_half")]
    if not rs:
        return cv
    padx = math.ceil(max(rs) * DECOR_PAD * 1.04 * cv.mw / 2 - cv.mw / 2)
    if padx <= cv.pad:
        return cv
    print(f"  [nail_ref] 손톱 밖으로 튀어나온 장식 (손톱 폭의 {max(rs):.2f}배) -> 표본 틀 옆 여백 {cv.pad}px -> {padx}px")
    return _ref_canvas(cv.m, cv.mw, cv.mh, padx)


def _size_ratios(tips, frames):
    """실제 크기 / luna 크기 비율 (믿을 만한 팁들의 가운데 값) - 자기 모양을 못 믿는 팁의 크기에 써요"""
    rl = sorted(f[3] / tips[k].info["luna_len"] for k, f in frames.items() if tips[k].info.get("luna_len"))
    rw = sorted(f[4] / tips[k].info["luna_wid"] for k, f in frames.items() if tips[k].info.get("luna_wid"))
    return (rl[len(rl) // 2] if rl else 0.95), (rw[len(rw) // 2] if rw else None)


def _tip_frame(k, t, luna_ax, frames, kl, kw, asp):
    """k번 팁의 (사진, (가운데 x, y, 기울기, 길이, 폭), 잰 방법)"""
    raw = _tip_raw(t)
    W, H = raw.size
    if k in luna_ax:
        return raw, luna_ax[k], "luna 가 잰 손톱 끝 · 뿌리 축"
    if k in frames:
        return raw, frames[k], "자기 모양 기준"
    ln = kl * t.info["luna_len"] if t.info.get("luna_len") else None
    if not ln:
        own = t.info.get("tip_mask")
        f = _mask_frame(own > 0) if own is not None else None
        ln = f[3] if f else 0.8 * H
    wd = kw * t.info["luna_wid"] if kw and t.info.get("luna_wid") else (t.info.get("luna_wid") or ln * asp)
    cx, cy = t.info.get("cut_center") or (W / 2, H / 2)
    return raw, (cx, cy, 0.0, ln, wd), "luna 크기 기준"


def _median(v):
    v = sorted(v)
    return v[len(v) // 2] if v else None


def _short_ratio(tips, fr, ref_r):
    """실제 팁 길이/폭 (팁마다 본체 폭 기준, 가운데 값). 표본보다 확실히 짧고 믿을 만할 때만, 아니면 None"""
    rs = []
    for k, (_, f_, _) in enumerate(fr):
        bw_ = _body_width(tips[k], f_) or f_[4]
        if bw_ > 1 and f_[3] > 1:
            rs.append(f_[3] / bw_)
    real = _median(rs)
    if not real or real >= 0.9 * ref_r:
        return None
    lr = _median([t.info["luna_len"] / t.info["luna_wid"] for t in tips if t.info.get("luna_len") and t.info.get("luna_wid")])
    why_not = None
    if real < NAIL_REF_FIT_MIN_RATIO:              # 길이가 폭보다 조금 긴 정도 이하 = 잘못 잰 팁일 가능성이 커요
        why_not = f"잰 길이/폭 {real:.2f} 이 너무 짧아 잘못 잰 것 같아요"
    elif lr and abs(real - lr) > 0.2 * lr:          # luna 세트 확인 크기와 다르면 믿지 않아요
        why_not = f"잰 길이/폭 {real:.2f} 이 luna 세트 확인({lr:.2f})과 많이 달라요"
    if why_not:
        print(f"  [nail_ref] 표본 길이 맞추기 건너뜀: {why_not} -> 표본 그대로")
        return None
    return real


def _fit_short(tips, fr, cv):
    """팁이 확실히 짧으면 표본을 세로로만 줄여요 (뿌리 쪽을 가짜로 채우지 않게) -> 새 캔버스 (아니면 그대로)"""
    import cv2
    import numpy as np
    ref_r = cv.mh / max(1.0, cv.mw)
    real = _short_ratio(tips, fr, ref_r)
    if real is None:
        return cv
    nmh = max(int(round(cv.mw * max(real * 1.03, NAIL_REF_FIT_MIN_RATIO))), int(round(cv.mh * NAIL_REF_FIT_MAX_CUT)), 8)
    m_ = cv2.resize(cv.m, (cv.mw, nmh), interpolation=cv2.INTER_LINEAR)
    m_ = ((m_ >= 128) * 255).astype(np.uint8)
    print(f"  [nail_ref] 팁이 표본보다 짧아요 (길이/폭 {real:.2f} < 표본 {ref_r:.2f}) -> 표본 길이를 "
          f"{cv.mh}px -> {nmh}px 로 줄여 맞춰요 (뿌리 쪽을 가짜로 채우지 않게)")
    return _ref_canvas(m_, cv.mw, nmh)


def _thumb_scale(tips, fr, cv):
    """엄지 기준 배율: 엄지(1번 팁)가 표본 틀에 꼭 맞는 배율 하나 (표본 px / 세트 사진 px). 못 정하면 None
    -> 팁마다 따로 키우거나 좌우로 늘리지 않아요 (엄지 > 새끼 크기 차이 그대로, 표본 틀 · 모양은 모두 같음)"""
    pps = [t.info.get("px_per_set") for t in tips]
    if not (NAIL_REF_THUMB_SCALE and all(pps)):
        return None
    _, f0, _ = fr[0]
    ln0, wd0 = f0[3], f0[4]
    bw = _body_width(tips[0], f0) if NAIL_REF_BODY_WIDTH else None
    wb = bw or wd0
    S = min(cv.mh / max(ln0, 1.0), cv.mw / max(wb, 1.0)) * pps[0]
    print(f"  [nail_ref] 엄지 기준 배율: 엄지 {wb:.0f}x{ln0:.0f}px"
          + (f" (장식 포함 폭 {wd0:.0f}px -> 손톱 본체 폭 {bw:.0f}px)" if bw and bw < wd0 - 1 else "")
          + f" 가 표본 틀 {cv.mw}x{cv.mh}px 에 꼭 맞게 -> 검지 · 중지 · 약지 · 새끼도 같은 배율 그대로")
    return S


def _ref_dst(ln, wd, cv, sc_):
    """같은 배율 sc_ 로 표본 상자 가운데에 (손톱 끝 맞춤) -> (dst 세 점, 팁 상자)"""
    import numpy as np
    hl, hw = ln * sc_ / 2, wd * sc_ / 2
    ccx, ccy = cv.px + cv.mw / 2, cv.pad + cv.mh / 2
    if NAIL_REF_ALIGN_TOP and 2 * hl < cv.mh:
        ccy = cv.pad + hl                                    # 손톱 끝 = 표본 손톱 끝 (빈 곳은 뿌리 쪽만)
    return np.float32([[ccx, ccy - hl], [ccx, ccy + hl], [ccx + hw, ccy]]), (ccx - hw, ccy - hl, ccx + hw, ccy + hl)


def _ref_affine(k, frame, cv, thumb_S, pps):
    """팁(돌아간 상자: 가운데 cx, cy · 기울기 · 폭 x 길이) -> 표본 상자. -> (변환, 팁 상자 또는 None, 설명 덧붙임)"""
    import cv2
    import numpy as np
    cx, cy, tilt, ln, wd = frame
    a = math.radians(tilt)
    ux, uy = math.sin(a), -math.cos(a)                        # 손톱 끝 쪽
    px, py = -uy, ux                                          # 오른쪽
    src = np.float32([[cx + ux * ln / 2, cy + uy * ln / 2], [cx - ux * ln / 2, cy - uy * ln / 2],
                      [cx + px * wd / 2, cy + py * wd / 2]])
    if thumb_S:            # 엄지 기준 배율 그대로 (가로 · 세로 같은 배율, 팁마다 따로 맞추지 않음), 가운데 맞춤
        sc_ = thumb_S / pps[k]
        dst, own = _ref_dst(ln, wd, cv, sc_)
        return cv2.getAffineTransform(src, dst), own, f" · 엄지 배율 {sc_:.2f}"
    if NAIL_REF_KEEP_RATIO:  # 디자인을 억지로 늘리지 않아요: 같은 배율로(길이 · 폭 비율 그대로) 표본 상자 안에
        dst, own = _ref_dst(ln, wd, cv, min(cv.mh / max(ln, 1.0), cv.mw / max(wd, 1.0)))
        return cv2.getAffineTransform(src, dst), own, ""
    p, q, mw, mh = cv.pad, cv.px, cv.mw, cv.mh
    dst = np.float32([[q + mw / 2, p], [q + mw / 2, p + mh], [q + mw, p + mh / 2]])
    return cv2.getAffineTransform(src, dst), None, ""


_REF_DROP_INFO = ("tip_mask", "tip_box", "tip_raw", "cut_rect", "cut_center", "luna_len", "luna_wid", "px_per_set",
                  "decor_half")


def _ref_warp(k, t, frk, cv, thumb_S, pps, rname):
    """팁 사진 하나를 표본 틀에 넣어요 -> 새 팁 사진"""
    import cv2
    import numpy as np
    from PIL import Image
    raw, frame, how = frk
    M, own, more = _ref_affine(k, frame, cv, thumb_S, pps)
    warped = cv2.warpAffine(np.asarray(raw.convert("RGB")), M, (cv.OW, cv.OH), flags=cv2.INTER_LANCZOS4,
                            borderMode=cv2.BORDER_CONSTANT, borderValue=TIP_BG_COLOR)
    decor = _decor_mask(t, M, frame, cv.OW, cv.OH) if NAIL_REF_KEEP_DECOR else None
    cut = _cut_ratio(t, M, frame, cv.mask, decor, own)
    if NAIL_REF_FILL:
        warped = _fill_sample_gaps(warped, t, M, frame, cv.mask, keep=decor)
    wim = Image.fromarray(warped)
    alpha, tmask = cv.soft, cv.mask
    if decor is not None:                                     # 표본 틀 밖으로 튀어나온 장식도 보이게
        alpha = np.maximum(cv.soft, cv2.GaussianBlur(decor, (0, 0), 1.0))
        tmask = np.maximum(cv.mask, decor)
    n = Image.composite(wim, Image.new("RGB", (cv.OW, cv.OH), TIP_BG_COLOR), Image.fromarray(alpha))
    n.info.update({kk: v for kk, v in t.info.items() if kk not in _REF_DROP_INFO})
    p, q = float(cv.pad), float(cv.px)
    n.info.update(tip_mask=tmask.copy(), tip_box=(q, p, q + cv.mw, p + cv.mh),
                  tip_raw=wim, nail_ref=rname, cut_ratio=cut[0], cut_detail=cut[1])
    _, _, tilt, ln, wd = frame
    print(f"    {k + 1}번 팁: 팁 {wd:.0f}x{ln:.0f}px · {tilt:+.0f}도 -> 표본 틀 {cv.mw}x{cv.mh}px ({how}{more})"
          + (f"  * 잘림 {cut[0] * 100:.0f}% ({cut[1]})" if cut[0] >= TIP_CUT_HINT else ""))
    return n


def apply_nail_ref(tips, shape=None, pick=None, measure=None):
    """세트의 팁 사진들(세운 뒤) -> nail_ref 표본 하나의 모양으로 모두 다시 딴 팁 사진들.
    ① 세트마다 표본 하나: 믿을 만한 팁 모양들 · luna 팁 모양과 가장 닮은 것
    ② 표본은 크기 · 모양을 바꾸지 않아요. 팁마다 팁의 기울기 · 길이 · 폭 · 자리(자기 모양이 믿을 만하면 그것, 아니면 luna 크기)를 재서
       팁 사진을 돌리고 좌우 · 상하로 늘려 표본 틀에 넣어요 -> 세트의 팁 5개 = 모두 같은 크기 · 같은 모양 (= 표본)
    디자인 픽셀은 바꾸지 않고 둘레 지우기 모양만 바꿔요. 표본이 없으면 None."""
    refs = load_nail_refs()
    if not refs or not tips:
        return None
    scores = [t.info.get("tip_score", tip_score(tip_check(t))) for t in tips]
    good = [k for k, t in enumerate(tips) if t.info.get("tip_mask") is not None and _mask_box(t.info["tip_mask"])
            and scores[k] >= TIP_TEMPLATE_MIN_SCORE and not t.info.get("tip_doubt") and not tip_cut_straight(t)]
    ri, log = _choose_ref(tips, good, shape, pick, len(refs))
    rname, rmask = refs[ri]
    print(f"  [nail_ref] 이 세트는 표본 '{rname}' 모양으로 팁을 따요  (닮은 정도: {', '.join(log)})")
    frames = {k: _mask_frame(_tight_tip_mask(tips[k])) for k in good}      # 실제 팁 색 부분으로 재요 (배경 테두리 빼고)
    frames = {k: f for k, f in frames.items() if f}
    luna_ax = _luna_axes(tips, measure)
    kl, kw = _size_ratios(tips, frames)
    asp = rmask.shape[1] / rmask.shape[0]                         # 표본의 폭/길이
    # 표본은 크기 · 모양을 바꾸지 않아요: 표본 그대로의 틀(캔버스 = 표본 크기, 마스크 = 표본 모양)에
    # 팁 사진을 돌리고 늘려서 넣어요 -> 한 세트의 팁 5개 = 모두 같은 크기 · 같은 모양
    cv = _ref_canvas(*_ref_mask(rmask))
    fr = [_tip_frame(k, t, luna_ax, frames, kl, kw, asp) for k, t in enumerate(tips)]
    if NAIL_REF_FIT_SHORT:
        cv = _fit_short(tips, fr, cv)
    cv = _decor_canvas(tips, fr, cv)
    thumb_S = _thumb_scale(tips, fr, cv)
    pps = [t.info.get("px_per_set") for t in tips]
    out = [_ref_warp(k, t, fr[k], cv, thumb_S, pps, rname) for k, t in enumerate(tips)]
    print(f"  [nail_ref] 팁 {len(out)}개 모두 표본 '{rname}' 그대로의 크기 · 모양 ({cv.OW}x{cv.OH}px)")
    return out


def apply_tip_shape(tips, refs=None, shape=None, pick=None, measure=None):
    """팁 모양 맞추기: nail_ref 표본이 있으면 표본으로 (NAIL_REF_USE), 없으면 팁마다 딴 그대로."""
    if NAIL_REF_USE:
        try:
            r = apply_nail_ref(tips, shape, pick, measure)
        except Exception as e:
            print(f"  ! nail_ref 표본으로 따기 실패 - 팁마다 딴 그대로: {type(e).__name__}: {e}")
            r = None
        if r is not None:
            return r
    return tips
