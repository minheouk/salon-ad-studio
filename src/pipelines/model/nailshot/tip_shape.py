"""세트의 팁 사진을 같은 크기 · 같은 배율로."""
from nailshot.config import TIP_BG_COLOR

TIP_SAME_SIZE = True          # 한 세트의 팁 5개를 같은 크기 · 같은 배율로 (가장 큰 팁의 자르는 크기 기준)

TIP_SAME_HEIGHT = 640         # 같게 맞춘 팁 사진의 높이 (px)


def _move_tip_info(info, k, ox, oy):
    """팁 info 의 좌표 · 길이를 k 배 + (ox, oy) 옮김에 맞춰요."""
    for kk in ("tip_box", "cut_rect"):
        if info.get(kk):
            b = info[kk]
            info[kk] = (b[0] * k + ox, b[1] * k + oy, b[2] * k + ox, b[3] * k + oy)
    if info.get("cut_center"):
        info["cut_center"] = (info["cut_center"][0] * k + ox, info["cut_center"][1] * k + oy)
    for kk in ("luna_len", "luna_wid"):
        if info.get(kk):
            info[kk] = info[kk] * k


def _place_tip(t, k, CW, CH, S):
    """팁 사진 하나를 k 배로 바꿔 CW x CH 판 가운데(팁 상자 가운데)에 놓아요 (info 의 좌표도 같이)."""
    import numpy as np
    from PIL import Image
    nw, nh = max(1, round(t.width * k)), max(1, round(t.height * k))
    box = t.info.get("tip_box") or (0, 0, t.width, t.height)
    ox = int(round(CW / 2 - (box[0] + box[2]) / 2 * k))
    oy = int(round(CH / 2 - (box[1] + box[3]) / 2 * k))

    def place(im, fill, res=Image.LANCZOS):
        c = Image.new(im.mode, (CW, CH), fill)
        c.paste(im.resize((nw, nh), res), (ox, oy))
        return c
    n = place(t.convert("RGB"), TIP_BG_COLOR)
    info = dict(t.info)
    if info.get("tip_raw") is not None:
        info["tip_raw"] = place(info["tip_raw"].convert("RGB"), (245, 245, 245))
    if info.get("tip_mask") is not None:
        info["tip_mask"] = np.asarray(place(Image.fromarray(info["tip_mask"]), 0, Image.NEAREST)).copy()
    _move_tip_info(info, k, ox, oy)
    info["px_per_set"] = S
    n.info.update(info)
    return n


def same_size_tips(tips, height=None):
    """세트의 팁 사진들 -> 모두 같은 크기의 사진, 같은 배율 (세트 사진 1px = 같은 px).
    사진 크기 = 팁들 중 가장 큰 자르는 크기(세트 사진 기준), 팁은 가운데. 팁 크기 차이(엄지 > 새끼)는 그대로 보여요."""
    height = height or TIP_SAME_HEIGHT
    scs = [t.info.get("px_per_set") for t in tips]
    if len(tips) < 2 or any(not s for s in scs):
        return tips
    Wset = max(t.width / s for t, s in zip(tips, scs))
    Hset = max(t.height / s for t, s in zip(tips, scs))
    S = height / Hset
    CW, CH = max(8, round(Wset * S)), height
    out = [_place_tip(t, S / s, CW, CH, S) for t, s in zip(tips, scs)]
    print(f"  [팁 크기 맞추기] {len(tips)}개 모두 {CW}x{CH}px · 같은 배율 (가장 큰 자르는 크기 기준)")
    return out
