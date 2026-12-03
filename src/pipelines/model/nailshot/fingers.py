"""손가락 배정 · 손가락별 프롬프트 문장."""
from nailshot.config import FINGER_LABELS_EN, FINGERS
from nailshot.geometry import box_text, geo_outline
from nailshot.images import _label_font
from nailshot.prompts_image import CLEAR_PAINT_EN, TIP_ORIENT_EN, TIP_TRANSFER_EN


def worn_text(tip_fingers, guide_geo, ref_hands=None, map_image=None):
    """장면 생성 지시 (팁 사진 없이): image 2 = 팁을 그대로 씌운 참조용 손. 같은 손가락끼리 그대로 옮겨요."""
    used = list(tip_fingers)
    shown = ", ".join(FINGERS[k - 1] for k in sorted(guide_geo))
    only = ", ".join(f"the {FINGERS[k - 1]} gets the {FINGERS[k - 1]}'s nail of image 2" for k in used)
    s = (" The nail designs are licensed originals: reproduce them exactly, never alter them. Image 2 is the WORN REFERENCE: another hand already wearing the exact press-on nails of this order, one "
         f"per finger ({shown}). It is the ONLY source of the nail designs. Transfer them finger to finger: {only}. "
         "Copy each nail EXACTLY as it is in image 2 - the same colors, translucency, patterns, decorations, 3D "
         "charms, characters and letters at the same places along the nail, the same finish - and keep its "
         "direction relative to the finger: what sits at the fingertip end in image 2 sits at the fingertip end in "
         "image 1, what sits at the cuticle stays at the cuticle. Only fit each nail to its new nail's angle, "
         "perspective, curvature and lighting. Never move a design to another finger, never swap neighbours, never "
         "mirror the order and never redesign, simplify or recolor anything. Take ONLY the nails from image 2 - never "
         "copy its hand, pose, skin, mirror, sweater or background. ")
    if ref_hands:
        parts = []
        for h in ref_hands:
            seen = []
            for k in range(1, 6):
                if k in h["nails"]:
                    x, y = h["nails"][k]
                    g = (h.get("geo") or {}).get(k)
                    where = (f"{FINGERS[k - 1]} nail from its cuticle at ({g['base'][0] * 100:.0f}% from left, "
                             f"{g['base'][1] * 100:.0f}% from top) to its fingertip end at ({g['tip'][0] * 100:.0f}%, "
                             f"{g['tip'][1] * 100:.0f}%)" + box_text(g) if g else
                             f"{FINGERS[k - 1]} nail at about ({x * 100:.0f}% from left, {y * 100:.0f}% from top)")
                    seen.append(where + (" -> its nail from image 2, its fingertip end at that fingertip end"
                                         if k in used else " -> keep as it is"))
                else:
                    seen.append(f"{FINGERS[k - 1]}: not visible")
            parts.append((f"hand {len(parts) + 1}: " if len(ref_hands) > 1 else "") + "; ".join(seen))
        s += "The fingers in image 1 have already been identified (anatomically): " + " | ".join(parts) + ". "
        if map_image:
            s += (f"Image {map_image} is a FINGER MAP: image 1 with a numbered marker on each of these nails (1 thumb, "
                  "2 index, 3 middle, 4 ring, 5 little) and an arrow from each nail's cuticle to its fingertip end - "
                  "only a guide, never draw the markers or arrows. ")
    return s


def finger_map(img, hands, use=None):
    """레퍼런스 사진 위에 손톱마다 손가락 번호(1=엄지 ... 5=새끼) 표시 -> 이미지 모델용 손가락 지도.
    hands: [{"side", "nails": {번호: (x, y) 0-1}}], use: 표시할 손가락 번호들 (None = 전부)."""
    from PIL import ImageDraw
    m = img.convert("RGB").copy()
    d = ImageDraw.Draw(m)
    W, H = m.size
    r = max(10, int(min(W, H) * 0.028))
    font = _label_font(int(r * 1.3))
    for h in hands or []:
        for num, g in sorted((h.get("geo") or {}).items()):      # 뿌리 -> 손톱 끝 화살표
            if use is not None and num not in use:
                continue
            (bx, by), (tx, ty) = (g["base"][0] * W, g["base"][1] * H), (g["tip"][0] * W, g["tip"][1] * H)
            if g.get("box"):                                      # 손톱 상자 윤곽 (모양 · 각도 안내)
                ol = geo_outline(g, W, H)
                d.line(ol + ol[:1], fill=(0, 200, 255), width=max(2, r // 6))
            d.line((bx, by, tx, ty), fill=(230, 0, 120), width=max(2, r // 4))
            import math
            a = math.atan2(ty - by, tx - bx)
            d.polygon([(tx, ty), (tx - r * math.cos(a - 0.5), ty - r * math.sin(a - 0.5)),
                       (tx - r * math.cos(a + 0.5), ty - r * math.sin(a + 0.5))], fill=(230, 0, 120))
        for num, (x, y) in sorted(h["nails"].items()):
            if use is not None and num not in use:
                continue
            cx, cy = x * W, y * H
            d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(255, 255, 255), outline=(230, 0, 120), width=max(2, r // 4))
            t = str(num)
            tw = d.textlength(t, font=font)
            d.text((cx - tw / 2, cy - r * 0.8), t, fill=(230, 0, 120), font=font)
    return m


def finger_assign(analysis, side):
    """팁 세트 인식 결과(tips_en, 왼쪽부터) + 손(left/right) -> [(손가락, 팁 설명, 팁 번호)]. 세트가 아니면 [].
    side == 'both' 이면 오른손 배정을 돌려줘요 (양손은 finger_text/finger_ko 에서 손마다 따로 써요)."""
    tips = [str(t).strip() for t in ((analysis or {}).get("tips_en") or []) if str(t).strip()]
    if not (analysis or {}).get("tipset") or not tips:
        return []
    # 오른손 · 왼손 모두: 1번 = 엄지, 2번 = 검지, 3번 = 중지, 4번 = 약지, 5번 = 새끼 (왼손도 뒤집지 않아요)
    n = min(5, len(tips))
    idx = list(range(n))
    return [(FINGERS[k], tips[i], i + 1) for k, i in enumerate(idx)]


def tips_by_finger(tips, side):
    """세트에서 왼쪽 -> 오른쪽 순서인 팁 사진들 -> 손가락 순서 [엄지, 검지, 중지, 약지, 새끼].
    오른손 · 왼손 모두 그대로 (1번 = 엄지 ... 5번 = 새끼, 왼손도 뒤집지 않아요)."""
    return list(tips or [])[:5]


def _finger_list(fa):
    return "; ".join(f"{f} = tip {i}: {t.rstrip('.')}" for f, t, i in fa)


def _ref_nail_where(h, k, used, img_no):
    """레퍼런스 손 h 의 손가락 k 손톱 자리 설명."""
    if k not in h["nails"]:
        return f"{FINGERS[k - 1]}: not visible"
    x, y = h["nails"][k]
    g = (h.get("geo") or {}).get(k)
    where = (f"{FINGERS[k - 1]} nail from its cuticle at ({g['base'][0] * 100:.0f}% from left, "
             f"{g['base'][1] * 100:.0f}% from top) to its fingertip end at ({g['tip'][0] * 100:.0f}%, "
             f"{g['tip'][1] * 100:.0f}%)" + box_text(g) if g else
             f"{FINGERS[k - 1]} nail at about ({x * 100:.0f}% from left, {y * 100:.0f}% from top)")
    return where + (f" -> tip {k} (image {img_no[k]}), the TOP of the tip image at that "
                    "fingertip end and its BOTTOM at that cuticle" if k in used else " -> keep as it is")


def _ref_hands_finger_text(ref_hands, used, img_no, map_image):
    """레퍼런스에서 인식한 손·손가락 위치 그대로"""
    parts = []
    for h in ref_hands:
        seen = [_ref_nail_where(h, k, used, img_no) for k in range(1, 6)]
        parts.append((f"hand {len(parts) + 1}: " if len(ref_hands) > 1 else "") + "; ".join(seen))
    return ("The fingers in image 1 have already been identified (anatomically): " + " | ".join(parts) + ". "
            + (f"Image {map_image} is a FINGER MAP: image 1 with a numbered marker on each of these nails "
               "(1 thumb, 2 index, 3 middle, 4 ring, 5 little) and an arrow from each nail's cuticle to its "
               "fingertip end - only a guide, never draw the markers or arrows. "
               if map_image else "")
            + "Paint each nail exactly at the position given for its finger. A finger that is not visible "
            "stays hidden: do not add, reveal or invent it, and its tip is simply not used. ")


def _tip_images_finger_text(side, first_tip_image, n_tip_images, tip_fingers, ref_hands, map_image, mirror):
    """팁 사진이 정답 -> 인식 모델이 쓴 글 설명(tips_en)은 보내지 않아요 (글이 틀려 디자인이 바뀌는 일이 없게)"""
    nums = list(tip_fingers or range(1, min(5, n_tip_images) + 1))
    fa = [(FINGERS[i - 1], "", i) for i in nums]
    img_no = {i: first_tip_image + j for j, (_, _, i) in enumerate(fa)}
    imgs = ", ".join(f"image {img_no[i]} = tip {i} ({f})" for f, _, i in fa)
    lst = "; ".join(f"{f} = tip {i} = image {img_no[i]}" for f, _, i in fa)
    labels = ", ".join(FINGER_LABELS_EN[i - 1] for _, _, i in fa)
    only = ", ".join(f"the {f} gets only tip {i}" for f, _, i in fa)
    head = (f" Image 2 is a FINGER CHART: {len(fa)} press-on nail tips of one set, separated and placed side by "
            + ("side like the fingers of this LEFT hand - mirrored: little, ring, middle, index, thumb from left to "
               "right (only the order is mirrored; every tip image itself is upright and NOT flipped), "
               if mirror else "side in the set's own order (thumb, index, middle, ring, little from left to right), ")
            + f"each labelled under it with its number and finger ({labels}). The "
            "labels are instructions only - never draw any text, numbers or labels in the result. Each tip is "
            f"also shown alone, enlarged: {imgs}. Each tip design belongs to EXACTLY ONE finger: {only}. Never "
            "move a design to another finger, never swap neighbouring designs, never repeat one design on two "
            "fingers and never mirror the order. ")
    if ref_hands:
        head += _ref_hands_finger_text(ref_hands, set(nums), img_no, map_image)
    head += TIP_TRANSFER_EN + CLEAR_PAINT_EN + " "
    if ref_hands:
        if len(ref_hands) > 1:
            return head + "Apply the set to EACH hand separately with the same finger mapping: " + lst + "."
        return head + "Put the tips on exactly like this: " + lst + "."
    if side == "both":
        return (head + "Image 1 shows BOTH a left hand and a right hand. Apply the set to EACH hand separately "
                "with the same finger mapping (identify each finger anatomically): " + lst + ".")
    return (head + f"The hand in image 1 is a {side or 'right'} hand. First identify each finger anatomically "
            "(thumb, index, middle, ring, little - by anatomy, not by its left/right position in the photo), "
            "then put the tips on exactly like this: " + lst + ".")


def finger_text(analysis, side, first_tip_image=None, n_tip_images=0, tip_fingers=None, ref_hands=None,
                map_image=None, mirror=False):
    """이미지 모델에 보낼 손가락별 지시 (세트가 아니면 빈 문자열). 양손(both)이면 같은 줄을 손마다 전부 적용.
    first_tip_image: 팁을 하나씩 잘라 함께 보낼 때 첫 팁 사진의 이미지 번호 (그 사진들이 정답, 글은 참고)
    tip_fingers: 보내는 팁 사진들이 각각 몇 번 손가락인지 [1=엄지 ... 5=새끼] (None = 1번부터 차례대로)
    ref_hands: 레퍼런스 사진에서 인식한 손들 [{"side", "nails": {번호: (x, y)}}] (None = 모름)
    map_image: 손가락 지도(레퍼런스 + 손톱 번호) 이미지 번호"""
    fa = finger_assign(analysis, "right" if side == "both" else side)
    if first_tip_image and (n_tip_images or tip_fingers):      # 팁 사진이 있으면 글 설명이 없어도 1번=엄지 ... 5번=새끼
        return _tip_images_finger_text(side, first_tip_image, n_tip_images, tip_fingers, ref_hands, map_image, mirror)
    if not fa:
        return ""
    n = len(fa)
    head = (f" Image 2 is a set of press-on nail tips; the tips are numbered 1 to {n} from left to right. "
            + TIP_ORIENT_EN + " So put each tip on its nail with the same orientation: the top end of the tip goes "
            "to the free edge at the fingertip and the bottom end to the cuticle - never upside down; keep each "
            "tip's pattern along the nail exactly as it runs from top to bottom in image 2." + CLEAR_PAINT_EN + " ")
    if side == "both":
        return (head + "Image 1 shows BOTH a left hand and a right hand. Apply the WHOLE set to EACH hand separately, "
                "with the same finger mapping on both hands (identify each finger anatomically, not by its position "
                "in the photo; every visible nail of both hands gets a tip; each finger has its own design - do not "
                "repeat one design on every nail): " + _finger_list(fa) + ".")
    return (head + f"The hand in image 1 is a {side or 'right'} hand. Identify each finger anatomically (not by its "
            "position in the photo) and put the tips on exactly like this (each finger has its own design - do not "
            "repeat one design on every nail): " + _finger_list(fa) + ".")


def finger_ko(analysis, side):
    ko = {"thumb": "엄지", "index finger": "검지", "middle finger": "중지", "ring finger": "약지", "little finger": "새끼"}
    one = lambda s: " · ".join(f"{ko[f]}={i}번" for f, _, i in finger_assign(analysis, s))
    return one(side)
