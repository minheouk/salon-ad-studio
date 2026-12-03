"""잘라 세운 팁의 모양 재기 · 검사 · 점수."""
from nailshot.config import TIP_BG_COLOR

TIP_SURE_RATIO = 1.15     # 팁 양 끝 폭 차이가 이 배 이상이면 "좁은 끝이 확실" (아니면 같은 세트의 확실한 팁 방향을 따라요)

TIP_REFINE_MIN_ASPECT = {"short": 0.8}  # tip_refine 결과로 인정하는 최소 세로/가로 (기본 1.05)

TIP_FLAT_END_OK = ("square", "coffin")  # 손톱 끝이 원래 평평한 모양 -> '끝 평평(잘림)' 감점을 하지 않아요

TIP_CUT_COLOR_DIFF = 60       # 창 끝 띠의 픽셀이 배경색과 이만큼(RGB 차이 합) 넘게 다르면 '팁 색'

TIP_CUT_SHARE = 0.10          # 창 끝 띠를 가로지르는 팁 색 줄이 창 폭(옆은 창 길이)의 이 비율을 넘으면 그 면에서 직선으로 잘림


def tip_hits_window(t, tol=0.025):
    """팁이 또렷하게 남긴 창(cut_rect) 끝까지 이어진 면 목록 (= 창 밖으로 나가 직선으로 잘림).
    창 안쪽 끝 띠(가운데 부분)의 픽셀이 배경색과 다르면(팁 색이면) 그 면에서 잘린 거예요. 팁 모양 마스크는 안 써요."""
    import numpy as np
    r, bg = t.info.get("cut_rect"), t.info.get("bg_color")
    src = t.info.get("tip_raw")
    src = src if src is not None else t
    if not r or bg is None:
        return _hits_by_mask(t, tol)
    a = np.asarray(src.convert("RGB")).astype(np.int16)
    h, w = a.shape[:2]
    x0, y0, x1, y1 = (int(round(v)) for v in r)
    # 창이 사진 밖까지 이어진 면 = 사진 가장자리가 곧 창 끝 (이 둘레는 흐리게 하지 않아서 흐린 흰색 기준은 쓰면 안 돼요:
    #   아주 연한 핑크 · 누드 팁 색이 흐린 흰색과 비슷해서 '배경'으로 보고 잘린 걸 놓쳐요)
    edge_side = {"위": y0 < 0, "아래": y1 > h}
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
    if x1 - x0 < 10 or y1 - y0 < 10:
        return []
    d = max(2, int(0.02 * (y1 - y0)))
    cw, chh = (x1 - x0) // 4, (y1 - y0) // 4
    strips = {"위": a[y0 + 1:y0 + 1 + d, x0 + cw:x1 - cw], "아래": a[y1 - 1 - d:y1 - 1, x0 + cw:x1 - cw],
              "왼쪽": a[y0 + chh:y1 - chh, x0 + 1:x0 + 1 + d], "오른쪽": a[y0 + chh:y1 - chh, x1 - 1 - d:x1 - 1]}
    # 배경 = 둘레 배경색 · 하얗게 흐린 배경색(옆 팁 구역) · 흐림 바탕색 - 이 중 어디에도 안 가까우면 '팁 색'
    bgv = np.array(bg, np.float32)
    refs_ = np.stack([bgv, 0.15 * bgv + 0.85 * 245.0, np.full(3, 245.0, np.float32)]).astype(np.int16)
    hits = []
    for nm, st_ in strips.items():
        if st_.size == 0:
            continue
        use = refs_[:1] if edge_side.get(nm) else refs_       # 사진 가장자리 면: 둘레 배경색하고만 비교
        dist = np.min(np.stack([np.abs(st_ - r_).sum(axis=2) for r_ in use]), axis=0)
        diff = dist > TIP_CUT_COLOR_DIFF
        # 띠를 가로지르는 팁 색 줄 수 (위 · 아래 = 세로줄, 옆 = 가로줄) 가 창 크기의 TIP_CUT_SHARE 넘으면 잘림
        lines = (diff.mean(axis=0) > 0.5).sum() if nm in ("위", "아래") else (diff.mean(axis=1) > 0.5).sum()
        size = (x1 - x0) if nm in ("위", "아래") else (y1 - y0)
        if lines > TIP_CUT_SHARE * size:
            hits.append(nm)
    return hits


def _hits_by_mask(t, tol=0.025):
    """팁 윤곽이 또렷하게 남긴 창(cut_rect)의 위 · 아래 · 옆 끝에 닿은 면 목록 (= 팁이 창 밖으로 이어져 직선으로 잘림)."""
    mk, r = t.info.get("tip_mask"), t.info.get("cut_rect")
    if mk is None or not r:
        return []
    b = _mask_box(mk)
    if not b:
        return []
    h, w = mk.shape
    dy, dx = tol * h, tol * w
    hits = []
    if b[1] <= r[1] + dy and r[1] > 1:
        hits.append("위")
    if b[3] >= r[3] - dy and r[3] < h - 1:
        hits.append("아래")
    if b[0] <= r[0] + dx and r[0] > 1:
        hits.append("왼쪽")
    if b[2] >= r[2] - dx and r[2] < w - 1:
        hits.append("오른쪽")
    return hits


def tip_cut_straight(t):
    """잘라 세운 팁이 둥글지 않고 직선으로 잘렸는지: 팁 모양을 못 땄거나, 팁 윤곽이 사진 가장자리에 닿았거나(잘림),
    손톱 끝 · 뿌리가 칼로 자른 듯 평평함 (스퀘어 · 코핀의 손톱 끝은 원래 평평해서 tip_check 가 빼요)."""
    chk = tip_check(t)
    if chk is None:
        return True
    if any(n.startswith(("가장자리", "끝 평평", "뿌리 평평")) for n in chk["notes"]):
        return True
    return bool(tip_hits_window(t))


TIP_MASK_SMOOTH = 0.04        # 팁 모양 모서리를 둥글게 하는 정도 (팁 폭 대비, 0 = 안 함)

TIP_TEMPLATE_MIN_SCORE = -0.6 # 기준 팁이 될 수 있는 최소 점수 (이보다 낮으면 모양을 믿을 수 없어요)


def _mask_box(mk):
    import numpy as np
    ys, xs = np.nonzero(mk)
    if len(xs) < 50:
        return None
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


TIP_RERANK = True            # (다시 켬 · 측정만) 잘못 잘린 팁은 범위를 바꿔 다시 자르고, 그래도 이상하면 luna 에 다시 확인 - 배경은 지우지 않아요 | 원래: 팁 하나씩 자른 결과를 점수로 확인 -> 의심스러우면 자르는 범위 · 방법을 바꾼 후보를 더 만들어 가장 좋은 것으로

TIP_RERANK_OK = -0.6          # 첫 후보 점수가 이보다 낮을 때만 후보를 더 만들어요 (0 = 흠 없음)

TIP_RERANK_WARN = -2.0        # 가장 좋은 후보도 이보다 낮으면 '확인 필요'

TIP_RERANK_TRIES = ((1.3, True), (1.0, False), (1.35, False))   # (자르는 범위 배율, 팁 모양 기준?) 후보

TIP_VERIFY = True             # 다시 골라도 점수가 낮은 팁은 luna 에 세트 사진과 잘린 결과를 보여주고 팁 위치를 다시 받아요 (세트당 최대 1번 호출)

TIP_VERIFY_BELOW = -0.6       # 이 점수보다 낮은 팁만 luna 에 다시 확인

TIP_VERIFY_MAX_MOVE = 0.45    # luna 가 다시 준 팁 위치가 원래 자리에서 팁 간격의 이 배 넘게 옮겨지면 안 써요 (번호 밀림 방지)


def _flat_end_penalty(mk, y0, y1, Lm, flat_ok, notes):
    """손톱 끝 · 뿌리는 둥글어서 좁아요 - 넓으면 잘린 면 -> 감점 (flat_ok: 스퀘어 · 코핀은 손톱 끝이 원래 평평해요)"""
    import numpy as np
    row = lambda yy: float((mk[int(yy)] > 0).sum())
    wmax = max(1.0, max(row(yy) for yy in np.linspace(y0, y1, 24)))
    pen = 0.0
    for nm, yy in (("끝", y0 + 0.04 * Lm), ("뿌리", y1 - 0.04 * Lm)):
        if nm == "끝" and flat_ok:
            continue
        f = row(yy) / wmax
        if f > 0.9:
            pen += (f - 0.9) * 10
            notes.append(f"{nm} 평평 {f:.2f}")
    return pen


def tip_check(t, luna_len=None):
    luna_len = luna_len if luna_len is not None else t.info.get("luna_len")
    """잘라 세운 팁 사진 -> 모양 검사 {"aspect": 길이/폭, "penalty": 세트 비교 없는 감점, "notes": [...]} 또는 None.
    감점: 팁 윤곽이 사진 가장자리에 닿음(잘림) · 인식 모델이 잰 길이보다 많이 짧거나 김 · 끝이나 뿌리가 칼로 자른 듯 평평함."""
    import math

    import numpy as np
    mk = t.info.get("tip_mask")
    if mk is None:
        return None
    ys, xs = np.nonzero(mk)
    if len(xs) < 50:
        return None
    h, w = mk.shape
    x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
    Lm, Wm = float(y1 - y0 + 1), float(x1 - x0 + 1)
    pen, notes = 0.0, []
    touch = sum((x0 <= 2, x1 >= w - 3, y0 <= 2, y1 >= h - 3))
    if touch:
        pen += 1.5 * touch; notes.append(f"가장자리에 닿음 {touch}")
    if luna_len:
        r = Lm / luna_len                      # 인식 모델 길이는 보통 10% 남짓 길어요
        d = max(0.0, abs(math.log(r / 0.9)) - 0.15)
        if d:
            pen += 4 * d; notes.append(f"길이 비 {r:.2f}")
    pen += _flat_end_penalty(mk, y0, y1, Lm, t.info.get("tip_shape") in TIP_FLAT_END_OK, notes)
    return {"aspect": Lm / Wm, "penalty": pen, "notes": notes}


def tip_score(chk, med_aspect=None):
    """tip_check 결과 + 세트의 보통 길이/폭 -> 점수 (0 = 흠 없음, 낮을수록 나빠요)."""
    import math
    if not chk:
        return -3.0                            # 팁 모양을 못 땄어요
    s = -chk["penalty"]
    if med_aspect:
        s -= 2.5 * max(0.0, abs(math.log(chk["aspect"] / med_aspect)) - 0.25)   # 엄지는 조금 넓어도 돼요
    return s


TIP_CLEAN = True          # (다시 켬 · 측정만) 팁 위치 · 크기만 재서 팁이 가운데 오게 다시 잘라요. TIP_MEASURE_ONLY 면 배경은 지우지 않아요 | 원래: 잘라 세운 팁에서 팁만 정확히 따서(천 · 판 배경 제외) 둘레를 단색으로 지워요

TIP_MEASURE_ONLY = True   # True = 팁 모양은 재기만 (위치 · 크기 · 잘림 확인용). 둘레 배경을 지우거나 팁 모양으로 오리지 않고,


                          #   잰 팁 상자 둘레로 팁이 가운데 오게 다시 자르기만 해요. 붙일 때도 팁 모양 대신 상자 안 둥근 네모로 붙여요
TIP_MEASURE_PAD = (0.14, 0.07)   # 다시 자를 때 팁 상자 둘레 여유 (가로, 세로 - 팁 폭 · 길이 비율)

TIP_CLEAR_EXTEND = 1.25   # 인식 모델이 잰 팁 길이가 딴 팁보다 이 배 넘게 길 때만 '투명한 끝이 빠졌다'고 보고 늘려요


def _shape_field(shape, u, v):
    """팁 상자 안 정규화 좌표 (u: -1~1 가로, v: -1(위=손톱 끝)~1(아래=뿌리)) -> 모양 거리 (<=1 이면 팁 안).
    round/None = 타원, square = 둥근 사각형, coffin = 위로 좁아지는 둥근 사각형, pointed = 위로 뾰족한 물방울."""
    import numpy as np
    if shape == "square":
        return (np.abs(u) ** 4 + np.abs(v) ** 4) ** 0.5           # 제곱해서 타원 식(u^2+v^2)과 같은 눈금
    if shape == "coffin":
        w = 1.0 - 0.3 * np.clip(-v, 0, 1)                         # 손톱 끝 쪽 폭 70%까지
        return (np.abs(u / w) ** 4 + np.abs(v) ** 4) ** 0.5
    if shape == "pointed":
        w = np.where(v < 0, np.maximum(0.05, 1.0 + v) ** 0.7, 1.0)  # 손톱 끝 쪽으로 점점 좁아져 뾰족
        return (u / w) ** 2 + v ** 2
    return u ** 2 + v ** 2


def tip_refine(t, shape=None, tlen=None):
    """세운 팁 사진 -> 팁만 딴 (마스크 uint8 0/255, 상자 (x0, y0, x1, y1)) 또는 (None, None).
    배경(천 · 판)은 결이 거칠고 팁은 매끈해요 -> 밝기 · 결(국소 표준편차) · 색 3채널로 GrabCut.
    shape / tlen: 세트의 팁 모양 · 길이 (luna) -> GrabCut 의 '팁일 것' 영역을 그 모양으로 잡아요 (없으면 타원).
    (예전 모양 재기는 윤곽선을 쓰는데, 니트 천의 결이 모두 윤곽선으로 잡혀 천까지 팁으로 묶였어요)"""
    import cv2
    import numpy as np
    a = np.asarray(t.convert("RGB"))
    h, w = a.shape[:2]
    if h < 32 or w < 16:
        return None, None
    box = t.info.get("tip_box") or (0.10 * w, 0.055 * h, 0.90 * w, 0.945 * h)
    x0, y0 = max(0, int(round(box[0]))), max(0, int(round(box[1])))
    x1, y1 = min(w, int(round(box[2]))), min(h, int(round(box[3])))
    if x1 - x0 < 8 or y1 - y0 < 8:
        return None, None
    lab = cv2.cvtColor(a, cv2.COLOR_RGB2LAB).astype(np.float32)
    L = lab[..., 0]
    s = max(2.0, w / 60.0)
    mu = cv2.GaussianBlur(L, (0, 0), s)
    sd = np.sqrt(np.maximum(cv2.GaussianBlur(L * L, (0, 0), s) - mu * mu, 0))
    chroma = np.hypot(lab[..., 1] - 128, lab[..., 2] - 128)
    feat = np.dstack([cv2.GaussianBlur(L, (0, 0), 1.0), np.clip(sd * 10, 0, 255),
                      np.clip(chroma * 4, 0, 255)]).astype(np.uint8)
    m = np.full((h, w), cv2.GC_BGD, np.uint8)
    m[y0:y1, x0:x1] = cv2.GC_PR_BGD
    cx, cy, rx, ry = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2, (y1 - y0) / 2
    yy, xx = np.mgrid[0:h, 0:w]
    el = _shape_field(shape, (xx - cx) / rx, (yy - cy) / ry)
    m[el <= 0.85 ** 2] = cv2.GC_PR_FGD
    m[el <= 0.35 ** 2] = cv2.GC_FGD
    try:
        cv2.setRNGSeed(1234)                       # 같은 사진이면 늘 같은 결과 (GrabCut 초기값이 무작위예요)
        cv2.grabCut(feat, m, None, np.zeros((1, 65)), np.zeros((1, 65)), 6, cv2.GC_INIT_WITH_MASK)
    except cv2.error:
        return None, None
    fg = ((m == cv2.GC_FGD) | (m == cv2.GC_PR_FGD)).astype(np.uint8)
    k = max(3, int(w / 40)) | 1
    fg = cv2.morphologyEx(fg, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    n, labm = cv2.connectedComponents(fg)
    c = labm[int(cy), int(cx)]
    if not c:
        return None, None
    cs, _ = cv2.findContours((labm == c).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    hull = cv2.convexHull(max(cs, key=cv2.contourArea))
    out = np.zeros((h, w), np.uint8)
    cv2.fillPoly(out, [hull], 255)
    bx, by, bw, bh = cv2.boundingRect(hull)
    if TIP_MASK_SMOOTH:                # 볼록 껍질의 꺾인 직선 모서리를 둥글게 (스퀘어 · 코핀은 조금만)
        sg = max(1.0, bw * (0.015 if shape in ("square", "coffin") else TIP_MASK_SMOOTH))
        out = ((cv2.GaussianBlur(out, (0, 0), sg) >= 128) * 255).astype(np.uint8)
    area, ref = float((out > 0).sum()), float(rx * ry * 4)
    if not (0.30 * ref <= area <= 0.98 * ref) or bh < TIP_REFINE_MIN_ASPECT.get(tlen, 1.05) * bw:   # 이상하면 예전 방식 그대로
        return None, None
    return out, (bx, by, bx + bw, by + bh)


def measure_recrop(t, mk, box, shape=None):
    """측정만 모드: 배경은 그대로, 잰 팁 상자(box) 둘레 여유(TIP_MEASURE_PAD)만 남기고 잘라 팁이 가운데 오게.
    mk(팁 모양 · t 와 같은 크기)는 잘림 확인 · 점수용으로 같이 잘라 들고 가요."""
    import numpy as np
    w, h = t.size
    bx0, by0, bx1, by1 = box
    px_, py_ = TIP_MEASURE_PAD[0] * (bx1 - bx0), TIP_MEASURE_PAD[1] * (by1 - by0)
    half = t.info.get("decor_half")          # 튀어나온 장식 끝까지의 반폭 (있으면 옆으로 그만큼 남겨요)
    if half:
        px_ = max(px_, half - (bx1 - bx0) / 2)
    cx0, cy0 = int(max(0, bx0 - px_)), int(max(0, by0 - py_))
    cx1, cy1 = int(min(w, bx1 + px_ + 1)), int(min(h, by1 + py_ + 1))
    raw = t.info.get("tip_raw")
    raw = (raw if raw is not None and raw.size == t.size else t).convert("RGB")
    out = raw.crop((cx0, cy0, cx1, cy1))
    out.info.update({k: v for k, v in t.info.items() if k not in ("tip_box", "tip_mask", "tip_raw", "cut_rect")})
    cr = t.info.get("cut_rect")
    if cr:
        out.info["cut_rect"] = (cr[0] - cx0, cr[1] - cy0, cr[2] - cx0, cr[3] - cy0)
    out.info["tip_box"] = (float(bx0 - cx0), float(by0 - cy0), float(bx1 - cx0), float(by1 - cy0))
    out.info["tip_mask"] = np.ascontiguousarray(np.asarray(mk)[cy0:cy1, cx0:cx1])
    out.info["tip_shape"] = shape if shape is not None else t.info.get("tip_shape")
    out.info["tip_raw"] = out.copy()
    return out


def tip_clean(t, luna_len=None, shape=None, tlen=None, recrop=True):
    """세운 팁 사진 -> 팁만 남기고 둘레(천 · 판 · 옆 팁)를 단색(TIP_BG_COLOR)으로 지운 사진.
    info["tip_box"] = 팁에 꼭 맞는 상자, info["tip_mask"] = 팁 모양 (붙일 때 이 모양 그대로 써요).
    팁 따기에서 투명한 끝이 빠졌으면(인식 모델이 잰 팁 길이가 더 길면) 그만큼 위(손톱 끝) 쪽으로 늘려요.
    팁을 못 따면 그대로 돌려줘요."""
    import cv2
    import numpy as np
    from PIL import Image
    mk, box = tip_refine(t, shape, tlen)
    if mk is None:
        return t
    h, w = mk.shape
    old = t.info.get("tip_box")
    bx0, by0, bx1, by1 = box
    bh = by1 - by0
    if luna_len and old and bh * TIP_CLEAR_EXTEND < luna_len <= (old[3] - old[1]) * 1.05:
        dy = min(by0, luna_len - bh)                       # 투명한 끝 = 위쪽(손톱 끝)으로 늘려요
        if dy > 2:
            cs, _ = cv2.findContours(mk, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
            pts = cs[0].reshape(-1, 2)
            cap = pts[pts[:, 1] < by0 + 0.3 * bh] - np.array([0, int(round(dy))])
            hull = cv2.convexHull(np.vstack([pts, cap]).astype(np.int32))
            mk = np.zeros((h, w), np.uint8)
            cv2.fillPoly(mk, [hull], 255)
            x, y, ww, hh = cv2.boundingRect(hull)
            bx0, by0, bx1, by1 = x, y, x + ww, y + hh
    if TIP_MEASURE_ONLY:          # 배경은 그대로 두고, 잰 팁 상자 둘레로 팁이 가운데 오게 다시 자르기만
        if recrop:
            return measure_recrop(t, mk, (bx0, by0, bx1, by1), shape)
        out = t.convert("RGB").copy()
        out.info.update({k: v for k, v in t.info.items() if k not in ("tip_box", "tip_mask", "tip_raw")})
        out.info.update(tip_box=(float(bx0), float(by0), float(bx1), float(by1)), tip_mask=mk, tip_shape=shape,
                        tip_raw=t.convert("RGB"))
        return out
    keep = cv2.dilate(mk, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
    keep = cv2.GaussianBlur(keep, (0, 0), max(1.0, w / 150.0))
    out = Image.composite(t.convert("RGB"), Image.new("RGB", t.size, TIP_BG_COLOR), Image.fromarray(keep))
    out.info["tip_box"] = (float(bx0), float(by0), float(bx1), float(by1))
    out.info["tip_mask"] = mk
    out.info["tip_shape"] = shape                # tip_check: 스퀘어 · 코핀은 '끝 평평' 감점 안 함
    out.info["tip_raw"] = t.convert("RGB")       # 둘레를 지우기 전 사진 (오리기 평가: luna 가 진짜 팁 범위를 봐요)
    return out


def tip_shape_mask(t):
    """팁 사진 -> 가운데 팁 모양 마스크 (bool 배열) 또는 None.
    배경(가장자리 색)과 색이 다른 부분 + 윤곽선(투명한 부분은 윤곽 · 광택으로만 보여요)을 합쳐 속을 채우고,
    가운데를 덮는 덩어리(없으면 가운데에 가까운 큰 덩어리)를 팁으로 봐요."""
    import cv2
    import numpy as np
    if t is None:
        return None
    a = np.asarray(t.convert("RGB"), np.int16)
    h, w = a.shape[:2]
    if h < 24 or w < 24:
        return None
    border = np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]])
    bg = np.median(border, axis=0)
    fg = (np.abs(a - bg).sum(axis=2) > 36).astype(np.uint8)
    gray = cv2.cvtColor(a.astype(np.uint8), cv2.COLOR_RGB2GRAY)
    edges = cv2.dilate(cv2.Canny(gray, 30, 90), np.ones((3, 3), np.uint8), iterations=2)
    fg = cv2.morphologyEx(np.maximum(fg, (edges > 0).astype(np.uint8)), cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    fg[[0, -1], :] = 0
    fg[:, [0, -1]] = 0
    flood = fg.copy()                                     # 속 채우기 (윤곽만 잡힌 투명 부분)
    cv2.floodFill(flood, np.zeros((h + 2, w + 2), np.uint8), (0, 0), 1)
    fg = np.maximum(fg, 1 - flood)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(fg)
    if n < 2:
        return None
    cx, cy = w / 2, h / 2
    hit = lab[int(cy), int(cx)]
    best = hit if hit > 0 else max(range(1, n), key=lambda i: stats[i, cv2.CC_STAT_AREA]
                                   - 4 * (abs(stats[i, 0] + stats[i, 2] / 2 - cx) + abs(stats[i, 1] + stats[i, 3] / 2 - cy)))
    m = lab == best
    if m.sum() < 0.04 * h * w or m.sum() > 0.80 * h * w:       # 너무 작거나 사진을 거의 채우면 팁 모양이 아님
        return None
    touch = sum(int(e.sum() > 0.25 * e.size) for e in (m[1], m[-2], m[:, 1], m[:, -2]))
    if touch >= 2:                                             # 두 면 이상에서 크게 잘렸으면 모양을 믿을 수 없어요
        return None
    return m


def _cut_by_circle(m, cx, cy, R, share=0.08):
    """원 안에서 딴 모양이 원 둘레에 잘렸는지 (= 팁이 원 밖으로 이어져서 모양을 믿을 수 없음)."""
    import cv2
    import numpy as np
    cs, _ = cv2.findContours(np.asarray(m, np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not cs:
        return True
    c = max(cs, key=cv2.contourArea).reshape(-1, 2).astype(np.float64)
    r = np.hypot(c[:, 0] - cx, c[:, 1] - cy)
    return float((r >= R - 3).mean()) > share


def tip_pose(m):
    """팁 모양 마스크 -> {"gx", "gy": 중심, "vx", "vy": 손톱 끝 쪽 단위 방향, "length", "width",
    "ratio": 넓은 끝 폭 / 좁은 끝 폭} 또는 None.
    ① 긴 쪽 = 손톱 길이(손톱 끝 <-> 손톱 뿌리) 축 ② 4개 면(긴 축의 양 끝 + 양 옆) 가까이에서 폭을 재서
    가장 좁은 면 = 손톱 끝. (긴 축 규칙이 먼저: 가장 좁은 면이 옆면이면 양 끝 중 더 좁은 쪽)"""
    import numpy as np
    if m is None:
        return None
    ys, xs = np.where(m)
    if len(xs) < 50:
        return None
    gx, gy = float(xs.mean()), float(ys.mean())
    dx, dy = xs - gx, ys - gy
    vals, vecs = np.linalg.eigh(np.cov(np.vstack([dx, dy])))
    ax, ay = vecs[:, int(np.argmax(vals))]                 # 긴 축
    s = dx * ax + dy * ay                                   # 긴 축 위치
    q = dx * -ay + dy * ax                                  # 옆 방향 위치
    s0, s1, q0, q1 = s.min(), s.max(), q.min(), q.max()
    Ls, Lq = s1 - s0, q1 - q0
    if Ls < 8 or Lq < 4:
        return None

    def band_width(along, across, lo, hi):
        """along 이 [lo, hi] 인 줄들마다 across 폭 -> 중앙값"""
        sel = (along >= lo) & (along <= hi)
        if sel.sum() < 5:
            return float("inf")
        a, c = np.round(along[sel]).astype(int), across[sel]
        ws = [c[a == v].max() - c[a == v].min() + 1 for v in np.unique(a)]
        return float(np.median(ws))

    sides = {"+": band_width(s, q, s1 - 0.25 * Ls, s1 - 0.08 * Ls),       # 긴 축 + 쪽 끝
             "-": band_width(s, q, s0 + 0.08 * Ls, s0 + 0.25 * Ls),       # 긴 축 - 쪽 끝
             "side1": band_width(q, s, q1 - 0.25 * Lq, q1 - 0.08 * Lq),   # 옆면
             "side2": band_width(q, s, q0 + 0.08 * Lq, q0 + 0.25 * Lq)}
    narrow = min(sides, key=sides.get)
    if narrow not in ("+", "-"):
        narrow = "+" if sides["+"] <= sides["-"] else "-"
    wide = "-" if narrow == "+" else "+"
    sign = 1.0 if narrow == "+" else -1.0
    return {"gx": gx, "gy": gy, "vx": float(ax * sign), "vy": float(ay * sign), "length": float(Ls + 1),
            "width": float(Lq + 1), "ratio": sides[wide] / max(1.0, sides[narrow])}


def orient_tip(t, seg=None, max_turn=None, keep_up=False):
    """팁 사진 1장을 똑바로 세워요 (디자인 픽셀은 그대로 - 돌리기 · 자르기만). 규칙은 tip_pose 와 같아요.
    긴 축은 항상 세로로 맞추고, 위 · 아래는 손톱 끝이 확실할 때만 뒤집어요 (애매하면 지금 방향 그대로).
    seg: 모양을 잴 때만 쓰는 사진 (옆 팁을 지운 것, t 와 같은 크기).
    max_turn: 이미 대략 세운 사진이면 긴 축을 이 각도(도)까지만 고쳐요 (더 크게 틀어지면 잘못 딴 모양으로 봐요).
    keep_up: 위 · 아래를 이미 정한 사진이면 절대 뒤집지 않아요 (기울기만 고쳐요).
    모양을 못 따거나 팁 하나의 모양이 아니면 t 를 그대로 돌려줘요."""
    import math

    import numpy as np
    from PIL import Image
    p = tip_pose(tip_shape_mask(seg if seg is not None else t))
    if not p or p["length"] < 1.2 * p["width"]:          # 옆 팁과 붙은 덩어리 등 -> 건드리지 않아요
        return t
    vx, vy = p["vx"], p["vy"]
    if max_turn is not None and abs(vy) < math.cos(math.radians(max_turn)):
        return t
    if (keep_up or p["ratio"] < TIP_SURE_RATIO) and vy > 0:   # 애매하거나 이미 정했으면 지금 위쪽 끝을 그대로 위로
        vx, vy = -vx, -vy
    deg = math.degrees(math.atan2(vy, vx)) + 90.0
    a = np.asarray(t.convert("RGB"))
    fill = tuple(int(v) for v in np.median(np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]]), axis=0))
    P = int(max(t.size))
    big = Image.new("RGB", (t.width + 2 * P, t.height + 2 * P), fill)
    big.paste(t, (P, P))
    cx, cy = p["gx"] + P, p["gy"] + P
    if abs(((deg + 180) % 360) - 180) > 1:
        big = big.rotate(deg, resample=Image.BICUBIC, center=(cx, cy), fillcolor=fill)
    hw, hh = 0.5 * p["width"] * 1.25, 0.5 * p["length"] * 1.12     # 팁 둘레만 (투명한 끝까지 여유 있게)
    x0, y0 = int(cx - hw), int(cy - hh)
    out = big.crop((x0, y0, int(cx + hw), int(cy + hh)))
    out.info["tip_box"] = (cx - 0.5 * p["width"] - x0, cy - 0.5 * p["length"] - y0,
                           cx + 0.5 * p["width"] - x0, cy + 0.5 * p["length"] - y0)
    r = t.info.get("cut_rect")
    if r:                      # 또렷한 창도 같이 돌리고 옮겨요 (돌린 창 안쪽 상자)
        a_ = math.radians(deg if abs(((deg + 180) % 360) - 180) > 1 else 0.0)
        ca, sa = math.cos(a_), math.sin(a_)
        pts_ = []
        for qx, qy in ((r[0], r[1]), (r[2], r[1]), (r[2], r[3]), (r[0], r[3])):
            dx, dy = qx + P - cx, qy + P - cy
            pts_.append((cx + dx * ca + dy * sa - x0, cy - dx * sa + dy * ca - y0))
        xs, ys = sorted(q[0] for q in pts_), sorted(q[1] for q in pts_)
        out.info["cut_rect"] = (xs[1], ys[1], xs[2], ys[2])
    return out
