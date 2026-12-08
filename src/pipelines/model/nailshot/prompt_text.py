"""프롬프트 조립 도우미 (뾰족한 팁 · 엄지 · 원본 비율 · 자연스러움 레벨)."""
import re

from nailshot.config import FINGERS
from nailshot.images import png_bytes
from nailshot.prompts_image import (
    GUIDE_ORIGINAL_RATIO,
    GUIDE_ORNAMENT_ORIGINAL_RATIO,
    LOOK_EN,
    NAIL_ART_KEEP_EN,
    ORIGINAL_LOW_EN,
    ORIGINAL_MID_EN,
    ORIGINAL_SET_EN,
    ORIGINAL_SOURCES_HIGH_EN,
    ORIGINAL_SOURCES_LOW_EN,
    ORIGINAL_SOURCES_MID_EN,
    ORNAMENT_ORIGINAL_EN,
    PHOTO_REAL_EN,
    POINTED_EN,
    POINTED_THUMB_EN,
    SCENE_EXACT_EN,
    SCENE_NATURAL_HIGH_EN,
    ORNAMENT_EXACT_3D_EN,
    SCENE_NATURAL_MID_EN,
    SCENE_OBJ,
    GUIDE_ORNAMENT_SOURCE_EN,
    ORNAMENT_AREAS_EN,
    SCENE_ORNAMENT_SOLID_EN,
    SCENE_ORNAMENT_SOURCE_EN,
    SCENE_REF_GUIDE_EN,
    SCENE_REF_ORIGINAL_EN,
    SCENE_STRICT_EN,
    SET_ORIGINAL_REF,
    THUMB_FREE,
    THUMB_FREE_EN,
    TIP_SHAPE_EN,
    TIP_SHAPE_LOCK,
)


def add_look(prompt, settings):
    """프롬프트에 LOOK 블록을 붙여요 (request.look_block 이 꺼져 있으면 그대로)."""
    if not (settings or {}).get("request", {}).get("look_block", True):
        return prompt
    return prompt.replace(PHOTO_REAL_EN, "") + LOOK_EN


# 뾰족한 팁(스틸레토 · 아몬드): 길고 가늘어서 방향이 조금만 틀어져도 끝이 크게 빗나가요
#   -> 길이 상한을 늘리고, Image-2 에 모양 · 위치 보정을 더 맡겨요 (위치는 손으로 고친 hand_info JSON 그대로)
POINTED_SHAPES = ("stiletto", "almond")

POINTED_HELP = True

POINTED_LEN_RANGE = (0.6, 1.8)        # 뾰족한 팁은 레퍼런스 손톱의 1.8배까지 길게 (보통 1.35배)


def is_pointed(analysis):
    return POINTED_HELP and (analysis or {}).get("nail_shape") in POINTED_SHAPES


ORNAMENT_PASTE_ALPHA_MIN = 0.9   # 동그란 사진: 장식(리본 · 참 · 비즈) 손가락 팁을 얹는 최소 진하기 (흐리면 장식이 반투명 유령이 돼요)
ORIGINAL_MIN_LONG = 1024     # Image-2 에 보내는 원본 세트 사진의 긴 쪽이 이보다 작으면 이 크기로 키워요
THUMB_PASTE_ALPHA = 0.45    # 모델에 보내는 대략 얹은 사진에서 엄지 팁의 진하기 (1 = 다른 손가락처럼 그대로, 낮을수록 '힌트'만)


def thumb_soft(fingers):
    """모델이 다시 그리는 사진에 팁을 얹을 때 엄지만 흐리게 -> {1: 진하기} 또는 None."""
    return {1: THUMB_PASTE_ALPHA} if THUMB_FREE and 1 in (fingers or []) and THUMB_PASTE_ALPHA < 1 else None


THUMB_CHAR_EN = (
    " THUMB CHARACTER: the thumb's tip carries a character / face (see CHARACTER DIRECTION). While re-rendering the "
    "thumb nail on the thumb's own nail bed, keep that character turned exactly as in the thumb's own tip image - the "
    "same end of the nail for its head, the same drawing, its 3D parts (ears, bows) complete. Never turn it upright, "
    "never flip or mirror it, even if it then looks upside down to the viewer.")


TINY_THUMB_RATIO = 0.35    # 장면의 엄지 손톱이 검지 · 중지 · 약지 손톱(가운데 값)의 이 비율보다 작으면 엄지를 안 보이는 것으로 봐요


def nail_area_px(g, W, H):
    """손톱 자리(geo, 비율) -> 넓이(px²). 상자 꼭짓점이 있으면 상자, 없으면 길이 x 폭."""
    import math
    c = (g.get("box") or {}).get("corners")
    if c and len(c) == 4:
        P = [(x * W, y * H) for x, y in c]
        return 0.5 * abs(sum(P[i][0] * P[(i + 1) % 4][1] - P[(i + 1) % 4][0] * P[i][1] for i in range(4)))
    L = math.hypot((g["tip"][0] - g["base"][0]) * W, (g["tip"][1] - g["base"][1]) * H)
    return L * float(g.get("w") or 0) * W


def thumb_too_small(geo, W, H, ratio=TINY_THUMB_RATIO):
    """장면 엄지 손톱이 다른 손톱보다 훨씬 작은지 -> (True/False, 비율)."""
    g1 = (geo or {}).get(1)
    others = sorted(nail_area_px(g, W, H) for k, g in (geo or {}).items() if k in (2, 3, 4))
    if not g1 or not others:
        return False, None
    r = nail_area_px(g1, W, H) / max(1.0, others[len(others) // 2])
    return r < ratio, r


def thumb_has_character(analysis):
    """엄지 팁에 캐릭터 · 얼굴이 있는지 (luna 가 본 팁 디자인 배치의 머리 방향)."""
    dirs = (analysis or {}).get("tip_char_dirs") or []
    return bool(dirs and dirs[0])


def thumb_text(analysis, fingers=None):
    """프롬프트용: 엄지를 더 자유롭게 다시 그리라는 지시 (뾰족한 세트는 pointed_text 의 엄지 지시가 대신해요)."""
    if not THUMB_FREE or is_pointed(analysis) or not (fingers is None or 1 in fingers):
        return ""
    return THUMB_FREE_EN + (THUMB_CHAR_EN if thumb_has_character(analysis) else "")


def pointed_text(analysis, fingers=None):
    if not is_pointed(analysis):
        return thumb_text(analysis, fingers)
    s = POINTED_EN.format(shape=(analysis or {}).get("nail_shape", "").upper())
    if not (fingers is None or 1 in fingers):
        return s
    return s + POINTED_THUMB_EN + (THUMB_CHAR_EN if thumb_has_character(analysis) else "")


# 팁 모양 판단 두 개 비교: 디자인 인식(nail_shape) vs 세트 확인(set_nail_shape, 팁 자르기 때 luna 가 세트 사진에서 본 모양)
#   2번 장면: 디자인 인식은 squoval(끝이 평평), 실제 팁은 둥근 타원 -> 프롬프트가 'straight flat free edge' 로 못 박아
#   각진 손톱이 나왔어요. 두 판단이 다른 갈래면 이름 대신 '각 팁 사진의 끝 모양 그대로' 로 보내요.
SHAPE_GROUP = {"almond": "round", "oval": "round", "round": "round", "square": "square", "squoval": "square",
               "coffin": "coffin", "stiletto": "pointed", "pointed": "pointed"}


def shape_conflict(analysis):
    """디자인 인식 모양과 세트 확인 모양이 다른 갈래(둥근 · 각진 · 코핀 · 뾰족)인지. 하나라도 모르면 False."""
    a = SHAPE_GROUP.get(str((analysis or {}).get("nail_shape") or "").lower())
    b = SHAPE_GROUP.get(str((analysis or {}).get("set_nail_shape") or "").lower())
    return bool(a and b and a != b)


# 투명 바탕 모순: 디자인 인식(tips_en)이 'No clear part' 라고 썼는데 세트 확인(팁 배치)은 같은 팁을 투명 바탕으로 쟀으면
#   잰 값을 따라요 (1번 장면: 투명 리본 팁을 '은회색 메탈릭, 투명 없음' 으로 적어 약지가 초록 · 리본이 중지에도 퍼짐)
CLEAR_MIN_SPAN = 30        # 투명 구간이 손톱 길이의 이 % 이상일 때만 (작은 투명 점 · 테두리는 바탕이 아니에요)
_CLEAR_WORD = re.compile(r"\b(clear|transparent|see-through|jelly)\b", re.I)
_NO_CLEAR = re.compile(r"\bno\s+clear\s+(?:part|section|area|base)s?\b[;:,.]?\s*", re.I)
_BASE_PHRASE = re.compile(r"(?:[\w-]+,?\s+){0,4}base\b", re.I)


def measured_clear_tips(tips_en, tips, hints):
    """-> (고친 tips_en, 고친 팁 번호들(0부터)). 고칠 게 없으면 (원래 목록, [])."""
    out, fixed = list(tips_en or []), []
    for k, items in enumerate(tip_layout_for(tips, hints)):
        if k >= len(out) or not _NO_CLEAR.search(str(out[k])):
            continue
        clear = [it for it in (items or []) if _CLEAR_WORD.search(str(it.get("what") or ""))
                 and it["fe_end"] - it["fe"] >= CLEAR_MIN_SPAN]
        if not clear:
            continue
        span = ", ".join(f"{it['fe']:.0f}-{it['fe_end']:.0f}%" for it in clear)
        rest = _BASE_PHRASE.sub("clear base", _NO_CLEAR.sub("", str(out[k])).strip(), count=1)
        out[k] = f"Clear transparent glossy base ({span}, measured on the tip photo); {rest}"
        fixed.append(k)
    return out, fixed


def reconcile_set_checks(an, tips, hints):
    """디자인 인식 결과를 세트 확인(잰 값)과 맞춰요 -> (새 analysis, 보고서 칸 dict). 추가 호출 없음."""
    notes = {}
    te, fixed = measured_clear_tips(an.get("tips_en"), tips, hints)
    if fixed:
        an = dict(an, tips_en=te)
        notes["투명 바탕 보정(세트 확인 값)"] = ", ".join(FINGERS[k] for k in fixed)
    set_shape = (hints or {}).get("luna_shape") or (hints or {}).get("shape")
    if set_shape:
        an = dict(an, set_nail_shape=set_shape)
        if shape_conflict(an):
            notes["팁 모양 판단 다름"] = (f"디자인 인식 {an.get('nail_shape')} / 세트 확인 {set_shape} "
                                     "-> 모양 이름 대신 팁 사진 끝 모양 그대로")
    return an, notes


def tip_shape_text(analysis, tips):
    """세트 팁의 끝 모양을 모든 손톱에 똑같이 - 프롬프트 문장. 모양을 모르면 ''."""
    if not TIP_SHAPE_LOCK:
        return ""
    s = (analysis or {}).get("nail_shape")         # luna 가 팁 사진을 보고 고른 모양 (프로그램 추정은 부정확해서 안 써요)
    if s not in TIP_SHAPE_EN or shape_conflict(analysis):     # 두 luna 판단이 다르면 모양 이름으로 못 박지 않아요
        return (" FREE-EDGE SHAPE: copy the free-edge outline of each tip image exactly (the same corners, curve or "
                "point, and the same length) - do not round off, square off, point, file or shorten any nail "
                "differently from its tip.")
    return (f" FREE-EDGE SHAPE (read from the tip photos, the SAME on every nail): {TIP_SHAPE_EN[s]}. Every nail in "
            "this photo must end in exactly this free-edge shape and keep the tip's length - copy the outline of each "
            "tip image; do not round off, square off, point, file or shorten any nail differently from the tips, and "
            "do not mix shapes between fingers.")


def guide_orig_ratio(settings=None):
    """settings.yaml banner.guide_original_ratio (0~100) -> 0~1. 동그란 사진을 그릴 때 [올린 원본 사진] 을 따르는 비율
    (나머지 = 엄지~새끼로 나눈 팁). 장면의 original_ratio 와는 따로예요."""
    if not SET_ORIGINAL_REF:
        return 0.0
    try:
        v = float((settings or {}).get("banner", {}).get("guide_original_ratio", GUIDE_ORIGINAL_RATIO * 100))
    except (TypeError, ValueError):
        v = GUIDE_ORIGINAL_RATIO * 100
    return max(0.0, min(100.0, v)) / 100.0


def guide_ornament_orig_ratio(settings=None):
    """settings.yaml banner.guide_ornament_original_ratio (0~100) -> 0~1. 동그란 사진에서 장식(비즈 · 진주 · 큐빅 · 참 ·
    캐릭터)이 있는 손가락만 [올린 원본 사진] 을 따르는 비율. guide_orig_ratio 보다 낮으면 그 손가락도 guide_orig_ratio 를 써요."""
    if not SET_ORIGINAL_REF:
        return 0.0
    try:
        v = float((settings or {}).get("banner", {}).get("guide_ornament_original_ratio",
                                                         GUIDE_ORNAMENT_ORIGINAL_RATIO * 100))
    except (TypeError, ValueError):
        v = GUIDE_ORNAMENT_ORIGINAL_RATIO * 100
    return max(0.0, min(100.0, v)) / 100.0


def guide_finger_ratios(settings, analysis, fingers):
    """동그란 사진 손가락별 원본 비율 -> (손 전체 비율, {장식 손가락: 비율}). 장식 손가락 비율이 손 전체보다 높을 때만 넣어요."""
    base = guide_orig_ratio(settings)
    orn = guide_ornament_orig_ratio(settings)
    if orn <= base:
        return base, {}
    return base, {k: orn for k in tip_ornaments(analysis, fingers)}


def ornament_original_text(boost, base, orig_ref):
    """장식 손가락만 원본을 따르라는 문장. 장식 손가락 비율이 67 이상이고 손 전체가 아직 그 구간이 아닐 때만 (아니면 '')."""
    hi = sorted(k for k, r in (boost or {}).items() if r >= 0.67)
    if not hi or base >= 0.67 or not orig_ref:
        return ""
    names = [FINGERS[k - 1] for k in hi]
    who = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    return ORNAMENT_ORIGINAL_EN.format(fingers=f"The {who} nail" + ("s" if len(names) > 1 else ""), ref=orig_ref)


def orig_ratio(settings):
    """settings.yaml banner.original_ratio (0~100) -> 0~1. 레퍼런스 장면을 그릴 때 [올린 원본 사진] 을 따르는 비율
    (나머지 = 동그란 사진). 동그란 사진에는 쓰지 않아요 (guide_orig_ratio)."""
    try:
        v = float((settings or {}).get("banner", {}).get("original_ratio", 70))
    except (TypeError, ValueError):
        v = 70.0
    return max(0.0, min(100.0, v)) / 100.0 if SET_ORIGINAL_REF else 0.0


def original_set_text(n, ratio):
    """원본 비중(0~1) 구간에 맞는 프롬프트 문장 + 출처 규칙. 0 이면 ''."""
    if ratio <= 0:
        return ""
    if ratio >= 0.67:
        body, rule = ORIGINAL_SET_EN, ORIGINAL_SOURCES_HIGH_EN
    elif ratio >= 0.34:
        body, rule = ORIGINAL_MID_EN, ORIGINAL_SOURCES_MID_EN
    else:
        body, rule = ORIGINAL_LOW_EN, ORIGINAL_SOURCES_LOW_EN
    return body.format(n=n) + rule.format(n=n)


def rough_soft(fingers, ratio=None, boost=None):
    """모델이 다시 그릴 사진에 팁을 얹을 때 손가락마다 진하기 -> {손가락: 진하기} (엄지는 더 흐리게).
    ratio(원본 비중 0~1)가 클수록 잘라낸 팁을 흐리게 얹어요: 0 -> 그대로(1.0), 100% -> 0.3. 원본을 안 보내면 엄지만.
    boost = {손가락: 비율} - 장식 손가락은 이 비율로 더 흐리게 (guide_finger_ratios)."""
    r = 0.43 if ratio is None else ratio
    boost = boost or {}
    if not SET_ORIGINAL_REF or (r <= 0 and not boost):
        return thumb_soft(fingers)
    alpha = lambda x: max(0.3, min(1.0, 1.0 - 0.7 * x))
    # 장식 손가락은 흐리게 얹지 않아요: 흰 리본 · 참을 반투명(0.5)으로 맨 손톱 위에 얹으면 '투명한 젤리 리본'이 되고,
    #   guide_natural_level 이 낮으면(정확히 복사) Image-2 가 그 유령 장식을 그대로 베껴요 (43.png 검지 리본).
    #   장식 손가락의 '원본을 더 보라'는 boost 는 프롬프트(ornament_original_text)로만 전해요.
    sf = {k: (max(alpha(r), ORNAMENT_PASTE_ALPHA_MIN) if k in boost else alpha(r)) for k in (fingers or [])}
    for k, v in (thumb_soft(fingers) or {}).items():
        sf[k] = min(sf.get(k, 1.0), v)
    return sf or None


def original_set_image(design, ratio=1.0):
    """Image-2 에 보낼 팁 세트 원본 사진 (긴 쪽 1536px 까지) -> (파일 이름, PNG 바이트, 형식) 또는 None (원본 비중 0 이면 안 보내요)."""
    if design is None or not SET_ORIGINAL_REF or ratio <= 0:
        return None
    from PIL import Image
    d = design.convert("RGB").copy()
    d.thumbnail((1536, 1536), Image.LANCZOS)
    if max(d.size) < ORIGINAL_MIN_LONG:    # 아주 작은 원본(예: 523x91 -> 팁 하나 45px)은 키워 보내요 - 장식이 몇 픽셀로 뭉개지지 않게
        f = ORIGINAL_MIN_LONG / max(d.size)
        d = d.resize((round(d.width * f), round(d.height * f)), Image.LANCZOS)
    return ("original_tip_set.png", png_bytes(d), "image/png")


def natural_level(settings):
    """settings.yaml banner.natural_level (0~100) -> 0~1. 레퍼런스 장면 사진에 네일을 얼마나 자연스럽게(vs 정확히 복사) 입힐지."""
    try:
        v = float((settings or {}).get("banner", {}).get("natural_level", 50))
    except (TypeError, ValueError):
        v = 50.0
    return max(0.0, min(100.0, v)) / 100.0


def scene_natural_prompt(prompt, level, exact_extra=False):
    """장면 프롬프트를 자연스러움 레벨에 맞게: 0~33 = 그대로(정확히 복사), 34~66 = 균형, 67~100 = 자연스러움 최우선
    (엄격한 '디자인을 단순화 · 변경 금지' 문장을 빼요)."""
    if level < 0.34:
        return prompt + (SCENE_EXACT_EN if exact_extra else "")
    if level >= 0.67:
        prompt = prompt.replace(SCENE_STRICT_EN, "").replace(NAIL_ART_KEEP_EN, "")
        return prompt + SCENE_NATURAL_HIGH_EN
    return prompt + SCENE_NATURAL_MID_EN


def scene_ref_text(g, o, side, nat, tip_detail=False):
    """장면 프롬프트의 참고 사진 설명 + 비율. g/o = 동그란 사진 / 원본 사진의 이미지 번호 (안 보내면 None).
    tip_detail = 손가락별 원본 팁 사진도 보내요 -> 디자인 디테일은 그 사진들이 기준 (비율 문장 대신)."""
    t = (SCENE_REF_GUIDE_EN.format(g=g, side=side) if g else "") + (SCENE_REF_ORIGINAL_EN.format(o=o) if o else "")
    if tip_detail:         # 동그란 사진이 틀린 디자인을 그렸어도 따라가지 않게: 손가락별 디자인은 팁 사진이 정해요
        t = t.replace("read from it which design goes on which finger and how each looks when worn",
                      "use it for where each nail sits and how a worn nail looks (it is a re-drawn preview and may "
                      "show a wrong design on a finger)")
        return t + ("Which finger gets which design and every design detail: the per-finger tip images (DESIGN "
                    "DETAIL SOURCE below)" + (f" and image {o}" if o else "") + "; the FINGER MAP below only says "
                    "where each finger's nail is.")
    if g and o:            # nat = 동그란 사진 비중 -> 구간별 출처 규칙
        if nat >= 0.67:
            t += (f"SOURCES: each nail's design, nail shape, length and direction = the worn example (image {g}); use "
                  f"image {o} only to check true colors and charms.")
        elif nat >= 0.34:
            t += (f"SOURCES: which finger gets which tip, direction, nail shape and length = the worn example (image "
                  f"{g}); colors, finish, translucency, glitter, patterns and charms = the original photo (image {o}).")
        else:
            t += (f"SOURCES: every design detail - colors, finish, patterns, charms and where they sit = the original "
                  f"photo (image {o}); which finger gets which tip and which way it points = the worn example (image "
                  f"{g}).")
        t += " Which finger gets which tip is the same in both."
    elif g:
        t += (f"Image {g} is the only design source: read each finger's design from THAT SAME finger in image {g} "
              f"(FINGER MAP and close-ups below), never from where a nail sits in the picture.")
    else:
        t += f"Image {o} is the only design source: tip 1 goes on the thumb ... tip 5 on the little finger."
    return t


# 세트에 같은(비슷한) 디자인이 여러 번 나올 때: '같은 디자인 두 번 금지' 규칙 때문에 모델이 한 손가락 디자인을 빼고
#   나머지를 한 칸씩 밀어 그리는 일이 있었어요 (예: 검지 · 새끼가 같은 빨강) -> 자기 번호 팁 기준으로 말해요
SAME_DESIGN_RULE_EN = (
    "Each finger shows ONLY its own tip (by its tip number) - never copy a neighbouring finger's design onto it and "
    "never leave a listed finger without its own design. Some sets repeat a design: when two fingers' own tips look "
    "the same (e.g. two plain red tips), that same design correctly appears on BOTH of those fingers - never skip, "
    "swap or shift designs to avoid a repeat.")


def _own_tip(k, g, o, from_guide):
    """손가락 k 의 디자인을 가리키는 말: 동그란 사진이 기준이면 '동그란 사진 속 그 손가락 손톱', 아니면 팁 번호"""
    if from_guide and g and not o:
        return f"{FINGERS[k - 1]} = its own nail in image {g}"
    return f"{FINGERS[k - 1]} = tip {k}" + (f" in image {o}" if o else "")


def scene_fingers_text(fingers, analysis=None, g=None, o=None, from_guide=False):
    """장면에 보이는 손가락 이름 + (안 보이는 손가락이 있으면) 그 손가락 디자인을 쓰지 말라는 문장.
    안 보이는 손가락이 있을 때 Image-2 가 동그란 사진의 '위치'로 맞추다 엄지 디자인을 새끼에 넣는 일이 있어서,
    보이는 손가락마다 팁 번호를, 빠지는 팁은 luna 설명(tips_en)으로 어떤 디자인인지 짚어 줘요 (구별용, 그리는 데는 안 씀)."""
    names = ", ".join(FINGERS[k - 1] for k in fingers)
    gone = [k for k in range(1, 6) if k not in fingers]
    tips = [solid_words(str(t).strip().rstrip(".")) for t in ((analysis or {}).get("tips_en") or []) if str(t).strip()]
    desc = lambda k, n=90: (f" ({tips[k - 1][:n]})" if len(tips) >= 5 and k <= len(tips) else "")
    keep = "; ".join(_own_tip(k, g, o, from_guide)
                     + (" (the rightmost tip)" if k == 5 and o else "") + desc(k, 70) for k in fingers)
    if not gone:           # 다 보여도 손가락마다 자기 팁 번호 + 짧은 설명으로 짚어 줘요
        return names, f". Each finger's own tip: {keep}"
    skip = "; ".join(f"the {FINGERS[k - 1]}'s tip" + (f" = tip {k} in image {o}" if o else "") + desc(k) for k in gone)
    return names, (f" (not in this photo: {', '.join(FINGERS[k - 1] for k in gone)}). HIDDEN FINGER RULE: {skip} - "
                   f"is NOT used as its own design: do not draw it for the missing finger and not on a finger that sits "
                   f"where it sits in the worn example. Each visible finger keeps its own tip: {keep}. If a visible "
                   f"finger's own tip looks like the hidden finger's tip, that visible finger still gets its own tip "
                   f"(the look-alike design appears on it - that is correct). Match by finger identity, never by "
                   f"position (e.g. the lowest nail in the worn example may be the thumb, while the lowest nail in "
                   f"image 1 is the little finger)")


def guide_natural_level(settings):
    """settings.yaml banner.guide_natural_level (0~100) -> 0~1. 동그란 사진에 네일을 얼마나 자연스럽게(vs 정확히 복사) 입힐지.
    0~33 = 정확히 복사, 34~66 = 균형, 67~100 = 자연스러움 최우선 (예전 고정값 = 100)."""
    try:
        v = float((settings or {}).get("banner", {}).get("guide_natural_level", 100))
    except (TypeError, ValueError):
        v = 100.0
    return max(0.0, min(100.0, v)) / 100.0


def scene_object(category):
    for k, v in SCENE_OBJ.items():
        if k in (category or ""):
            return v
    return ("a drink or an object", "drink or the liquid in the object")


FINGER_NAMES_EN = ("thumb", "index finger", "middle finger", "ring finger", "little finger")


def tip_layout_for(tips, hints):
    """팁마다 luna 디자인 배치 (세트 사진 가로 위치로 1:1 짝) -> [배치 목록 또는 None].
    두 팁이 같은 배치에 짝지어지거나(luna 가 센 팁 수가 다름) 팁 간격의 절반보다 멀면 그 팁은 None
    -> 다른 손가락의 배치(캐릭터 방향 · 무늬 구간)가 붙지 않게."""
    tips = tips or []
    lays = [(x, it) for x, it in ((hints or {}).get("layouts") or []) if it]
    sxs = [t.info.get("set_x") for t in tips]
    if not lays:
        return [None] * len(tips)
    if any(s is None for s in sxs):
        return [L[1] for L in lays] if len(lays) == len(tips) else [None] * len(tips)
    pick = [min(range(len(lays)), key=lambda j: abs(lays[j][0] - s)) for s in sxs]
    xs = sorted(sxs)
    gaps = sorted(b - a for a, b in zip(xs, xs[1:]))
    tol = 0.5 * gaps[len(gaps) // 2] if gaps else 1.0
    out = [lays[j][1] if pick.count(j) == 1 and abs(lays[j][0] - sxs[k]) <= tol else None for k, j in enumerate(pick)]
    bad = [k + 1 for k, o in enumerate(out) if o is None]
    if bad:
        print(f"  [디자인 배치] luna 팁 {len(lays)}개 · 자른 팁 {len(tips)}개 - {bad}번 팁은 짝이 1:1로 맞지 않아 배치를 안 써요")
    return out


_HEAD_EN = {"top": "toward the FREE EDGE (fingertip end)", "bottom": "toward the CUTICLE",
            "left": "toward the LEFT side of its tip image", "right": "toward the RIGHT side of its tip image"}


def character_dir_hints(tips, hints):
    """캐릭터 · 얼굴이 있는 팁 -> 손가락별 '머리가 어느 쪽' 문장 (없으면 None). 모델이 캐릭터를 바로 세우는 걸 막아요."""
    out = []
    for k, items in enumerate(tip_layout_for(tips, hints)):
        cs = [it for it in (items or []) if it.get("head") in _HEAD_EN and it.get("kind") in ("character", "charm3d", "other")]
        if not cs or k >= len(FINGER_NAMES_EN):
            out.append(None)
            continue
        what = "character / face" if ORNAMENT_SHAPE_FROM_IMAGES else cs[0]["what"]
        out.append(f"{FINGER_NAMES_EN[k]}: the {what} has the top of its head {_HEAD_EN[cs[0]['head']]}"
                   + (", so it is drawn upside down on the nail" if cs[0]["head"] == "bottom" else ""))
    return out


ZONE_KINDS_3D = ("character", "charm3d")

ZONE_HEAD_EN = " DESIGN ZONES (measured on each tip photo; 0% = free edge, 100% = cuticle): "

ZONE_TAIL_EN = (". Keep every pattern, color and plain area inside its own zone on its own nail - never spread a "
                "pattern into a plain zone and never copy a pattern from a neighbouring finger, even when two fingers "
                "have a similar pattern. If a zone disagrees with the nail design you see in the images, follow the "
                "images.")


def _zone_part(it):
    side = f" on the {it['side']}" if it.get("side") in ("left", "right") else ""
    if ORNAMENT_SHAPE_FROM_IMAGES and it.get("kind") in ZONE_KINDS_3D:     # 비즈 · 참 · 캐릭터는 이름을 안 써요 (모양은 사진에서)
        name = "3D character" if it.get("kind") == "character" else "3D ornament"
        return f"{name} (shape as in its own tip image) {it['fe']:.0f}-{it['fe_end']:.0f}%{side}"
    raised = " (3D)" if it.get("kind") in ZONE_KINDS_3D and "3d" not in it["what"].lower() else ""
    return f"{it['what'][:40]}{raised} {it['fe']:.0f}-{it['fe_end']:.0f}%{side}"


def tip_zone_hints(tips, hints):
    """팁마다 luna 가 세트 확인에서 잰 무늬 구간 문장 (손톱 끝 0% ~ 뿌리 100%) -> [문장 또는 None].
    손톱 전체가 한 디자인(모든 구간이 0~100%)이면 None (적을 게 없어요). 짝이 1:1로 안 맞는 팁도 None."""
    out = []
    for k, items in enumerate(tip_layout_for(tips, hints)):
        its = [it for it in (items or []) if str(it.get("what") or "").strip()][:4]
        split = any(it["fe"] > 5 or it["fe_end"] < 95 for it in its)
        if k >= len(FINGER_NAMES_EN) or not split:
            out.append(None)
            continue
        out.append(f"{FINGER_NAMES_EN[k]}: " + ", ".join(_zone_part(it) for it in its))
    return out


def zone_text(analysis, fingers):
    """프롬프트용: 손가락별 무늬 구간 (구간이 나뉜 손가락만). 없으면 빈 문장."""
    zs = (analysis or {}).get("tip_zones") or []
    lines = [zs[f - 1] for f in (fingers or []) if 1 <= f <= len(zs) and zs[f - 1]]
    return (ZONE_HEAD_EN + " | ".join(lines) + ZONE_TAIL_EN) if lines else ""


def tip_3d_zones(tips, hints):
    """세트 확인에서 luna 가 잰 팁 배치 중 입체(캐릭터 · 3D 장식) 구간만 -> 손가락마다 [{"fe", "fe_end", "side", "kind"}]
    (팁 순서 = 엄지 ... 새끼, 손톱 끝 0% ~ 뿌리 100%). 디자인 인식(tip_ornaments)이 놓친 장식을 잡는 두 번째 출처예요."""
    out = []
    for items in tip_layout_for(tips, hints):
        out.append([{"fe": it["fe"], "fe_end": it["fe_end"], "side": it.get("side") or "center", "kind": it["kind"]}
                    for it in (items or []) if it.get("kind") in ZONE_KINDS_3D])
    return out


ZONE_SAME_ORNAMENT = 0.4    # 디자인 인식 장식과 세트 확인 3D 구간이 짧은 쪽 길이의 이 비율 넘게 겹치면 같은 장식


def _overlap(a, b):
    """두 구간 (시작 %, 끝 %) 이 짧은 쪽 길이 대비 얼마나 겹치는지 (0~1)"""
    inter = min(a[1], b[1]) - max(a[0], b[0])
    return max(0.0, inter) / max(1.0, min(a[1] - a[0], b[1] - b[0]))


def _pct_range(item, a_key, b_key):
    a, b = _num(item.get(a_key), 0, 100), _num(item.get(b_key), 0, 100)
    return tuple(sorted((a, b))) if a is not None and b is not None else None


def _analysis_ornaments(analysis, fingers):
    """① 디자인 인식(tip_ornaments) -> {손가락: [장식]}"""
    out = {}
    for item in (analysis or {}).get("tip_ornaments") or []:
        ok = isinstance(item, dict) and type(item.get("tip")) is int and item["tip"] in fingers
        detail = item.get("detail") if ok else None
        if isinstance(detail, str) and detail.strip():
            out.setdefault(item["tip"], []).append(
                {"detail": detail.strip()[:140], "raised": item.get("raised") is not False,
                 "range": _pct_range(item, "start_pct", "end_pct"), "side": item.get("side"), "item": item})
    return out


def _zone_ornament(z, known):
    """② 세트 확인의 입체 구간 하나 -> 장식 (디자인 인식이 이미 잡은 장식과 겹치면 None)"""
    rng = _pct_range(z, "fe", "fe_end")
    if rng and any(o["range"] and _overlap(rng, o["range"]) > ZONE_SAME_ORNAMENT for o in known):
        return None
    name = "3D character" if z.get("kind") == "character" else "3D ornament"
    item = {"start_pct": rng[0] if rng else None, "end_pct": rng[1] if rng else None, "side": z.get("side")}
    return {"detail": f"{name} (found in the set check)", "raised": True, "range": rng, "side": z.get("side"),
            "item": item}


def ornament_items(analysis, fingers):
    """손가락마다 장식 목록 -> {손가락: [{"detail", "raised", "range": (시작 %, 끝 %) 또는 None, "side", "item"}]}.
    출처 둘을 합쳐요: ① 디자인 인식(tip_ornaments, 손가락별 팁 사진) ② 세트 확인 배치(tip_3d_zones)의 입체 구간.
    ② 에만 있는 입체 구간(①이 놓친 장식)도 그 손가락의 입체 장식으로 넣어요. 엄지 ~ 새끼 어느 손가락이든 같은 규칙.
    raised 가 없으면(예전 인식 결과) 입체로 봐요 - 평면으로 그려지는 것보다 덜 위험해요."""
    fingers = set(fingers or ())
    out = _analysis_ornaments(analysis, fingers)
    for k, zones in enumerate((analysis or {}).get("tip_3d_zones") or [], 1):
        for z in (zones or []) if k in fingers else []:
            o = _zone_ornament(z, out.get(k, []))
            if o:
                out.setdefault(k, []).append(o)
    return out


def tip_ornaments(analysis, fingers):
    """장식이 확인된 팁만 손가락 번호로 반환해요 -> {팁 번호: [(설명, 입체 여부, 위치 · 방향 문장), ...]}.
    출처 = ornament_items (디자인 인식 + 세트 확인의 입체 구간). 위치 · 방향은 손톱 끝을 위로 놓고 잰 값 (없으면 빈 문장)."""
    return {k: [(o["detail"], o["raised"], ornament_place_text(o["item"])) for o in its]
            for k, its in ornament_items(analysis, fingers).items()}


_SIDE_EN = {"left": "on the left side of the nail", "center": "centered across the nail",
            "right": "on the right side of the nail"}
_POINT_EN = {"free_edge": "the free edge", "cuticle": "the cuticle", "left": "the nail's left side",
             "right": "the nail's right side"}


def _num(v, lo, hi):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return max(lo, min(hi, x)) if x == x else None


def _angle_text(v):
    """장식 주축 각도 (손톱 가로 방향 기준, 오른쪽 끝이 손톱 끝 쪽으로 올라가면 +) -> 문장 또는 ''"""
    ang = _num(v, -90, 90)
    if ang is None:
        return ""
    if abs(ang) <= 12:
        return "its main axis lies straight across the nail"
    if abs(ang) >= 78:
        return "its main axis runs along the nail"
    return (f"its main axis is tilted {abs(ang):.0f} degrees from straight across, its right end "
            + ("up toward the free edge" if ang > 0 else "down toward the cuticle"))


def ornament_place_text(item):
    """luna 가 잰 장식 위치 · 방향 -> 영어 문장 (손톱 끝을 위로 놓고 본 기준). 잰 값이 없으면 ''."""
    a, b = _num(item.get("start_pct"), 0, 100), _num(item.get("end_pct"), 0, 100)
    bits = []
    if a is not None and b is not None:
        a, b = sorted((a, b))
        bits.append(f"at {a:.0f}-{b:.0f}% of the length")
    if item.get("side") in _SIDE_EN:
        bits.append(_SIDE_EN[item["side"]])
    ang = _angle_text(item.get("angle_deg"))
    if ang:
        bits.append(ang)
    if item.get("points_to") in _POINT_EN:
        bits.append(f"top faces {_POINT_EN[item['points_to']]}")
    how = "" if ORNAMENT_SHAPE_FROM_IMAGES else str(item.get("orientation_en") or "").strip().rstrip(".")[:80]
    if how:
        bits.append(how)
    if not bits:
        return ""
    return "; ".join(bits)


ORNAMENT_SHAPE_FROM_IMAGES = True   # 비즈 · 큐빅 · 진주 · 참 모양은 글로 적지 않고 그 손가락 팁 사진 + 원본 세트 사진의 같은 팁만 보고
                                    #   그대로 옮기게 해요 (luna 가 '리본 · 꽃 모양'처럼 이름을 잘못 붙이면 그 글대로 그려져서)
                                    #   글에는 손가락 · 개수 · 위치 · 각도만 남아요. False = 예전처럼 luna 설명을 글로 보냄

ORNAMENT_LOOK_HEAD_EN = (" ATTACHED ORNAMENTS (beads, rhinestones, pearls, charms, 3D shapes - finger by finger, "
                         "where each one sits): ")

ORNAMENT_LOOK_EN = (" The ornaments' look is deliberately NOT described in words. For each finger look ONLY at that "
                    "finger's own tip image and the same tip in the original tip-set photo, and copy every ornament "
                    "exactly as it is there: its outline shape (whatever it is - a cross, hook, letter, heart, star, "
                    "bead outline, character ...), the number, size, color and arrangement of its stones, beads or "
                    "pearls, and its direction. Never turn it into a different shape (no bow, flower or heart that is "
                    "not there), never simplify or tidy it up, never add ornaments, and never take an ornament from a "
                    "neighbouring finger's image.")

ORNAMENT_HEAD_EN = (" ATTACHED ORNAMENTS (keep each one only on its own finger, with its count, exactly as in its tip "
                    "image): ")

ORNAMENT_RAISED_EN = (" Every ornament marked 3D is RAISED: it stands up off the nail surface with real thickness, "
                      "rounded edges, its own highlights and a small soft shadow on the nail (clear or jelly parts stay "
                      "see-through but still thick) - never flatten it into a printed, painted or outlined pattern.")

ORNAMENT_PLACE_EN = (" PLACEMENT was measured on each tip with its free edge up (0% = free edge, 100% = cuticle; "
                     "left / right as seen in that tip): put every ornament at exactly that spot and angle on its worn "
                     "nail, measured the same way from that nail's free edge, even if the worn example shows it "
                     "elsewhere or turned.")


def _look_refs(finger, tip_refs, orig_ref):
    """장식 모양을 볼 그림: 그 손가락 팁 사진 + 원본 세트 사진의 같은 팁 (왼쪽부터 1 엄지 ... 5 새끼)"""
    refs = [tip_refs[finger]] if tip_refs.get(finger) else []
    if orig_ref and not any(orig_ref in r for r in refs):
        refs.append(f"tip {finger} from the left in {orig_ref}")
    return refs


def ornament_text(analysis, fingers, tip_refs, worn_refs=None, orig_ref=None):
    """장식이 있는 손가락만: 손가락마다 장식 · 3D 여부 · 잰 위치와 방향 한 줄씩 + 공통 규칙은 한 번만.
    ORNAMENT_SHAPE_FROM_IMAGES 면 장식 모양은 글로 안 쓰고 그 손가락 팁 사진(+ 원본 세트 사진의 같은 팁)만 가리켜요.
    orig_ref = 원본 세트 사진 이름 (예: 'image 7') - 없으면 팁 사진만."""
    orn = tip_ornaments(analysis, fingers)
    if not orn:
        return ""
    look = ORNAMENT_SHAPE_FROM_IMAGES
    lines, any_raised, any_place = [], False, False
    for finger, items in orn.items():
        if look:
            src = _look_refs(finger, tip_refs, orig_ref)
            refs = [f"copy its exact shape only from {' and '.join(src)}"] if src else []
        else:
            refs = [f"details from {tip_refs[finger]}"] if tip_refs.get(finger) else []
        if (worn_refs or {}).get(finger):
            refs.append(f"fit to the nail's angle and curvature with {worn_refs[finger]}")
        for n, (detail, raised, place) in enumerate(items, 1):
            any_raised, any_place = any_raised or raised, any_place or bool(place)
            what = (f"ornament {n} of {len(items)}" if len(items) > 1 else "one ornament") if look else detail.rstrip(".")
            lines.append(f"{FINGERS[finger - 1]}: {what} ({'3D' if raised else 'flat'})"
                         + (f" - placement: {place}" if place else "") + (f" - {', '.join(refs)}" if refs else ""))
    return ((ORNAMENT_LOOK_HEAD_EN if look else ORNAMENT_HEAD_EN) + " | ".join(lines) + "."
            + (ORNAMENT_LOOK_EN if look else "")
            + (ORNAMENT_RAISED_EN if any_raised else "") + (ORNAMENT_PLACE_EN if any_place else "")
            + " Keep them on partially visible nails too.")


def raised_fingers(analysis, fingers):
    """입체(raised) 장식이 있는 손가락 번호들 (정렬). 엄지 ~ 새끼 중 어느 손가락이든, 출처 = ornament_items"""
    return sorted(k for k, its in ornament_items(analysis, fingers).items() if any(o["raised"] for o in its))


def _nails_of(ks):
    names = [FINGERS[k - 1] for k in ks]
    who = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    return f"the {who} nail" + ("s" if len(names) > 1 else "")


def ornament_areas_text(analysis, fingers):
    """입체 장식이 있는 '부분'만 손가락마다 -> 'index finger nail: 39-62% of its length (centered); ...' (없으면 '')"""
    parts = []
    for k, its in sorted(ornament_items(analysis, fingers).items()):
        spots = []
        for o in its:
            if not o["raised"]:
                continue
            side = {"left": ", left side", "right": ", right side"}.get(o.get("side") or "", "")
            spots.append(f"{o['range'][0]:.0f}-{o['range'][1]:.0f}%{side}" if o["range"] else "its ornament only")
        if spots:
            parts.append(f"{FINGERS[k - 1]} nail: " + ", ".join(dict.fromkeys(spots)))
    return "; ".join(parts)


def ornament_3d_text(analysis, fingers, solid=True):
    """입체 장식이 있는 부분만: 그 부분 목록 + (solid) 재질별 입체 묘사 + '정확히 복사' 예외 + '나머지는 평면' 규칙."""
    hit = raised_fingers(analysis, fingers)
    if not hit:
        return ""
    areas = ornament_areas_text(analysis, fingers)
    return (ORNAMENT_AREAS_EN.format(areas=areas)
            + (SCENE_ORNAMENT_SOLID_EN if solid else "")
            + ORNAMENT_EXACT_3D_EN.format(fingers=_nails_of(hit)))


def ornament_source_text(analysis, fingers, orig_ref, worn_ref=""):
    """장면: 입체 장식 부분만 모양 출처 = 팁 사진 + 원본 세트 사진 (동그란 사진은 자리만). orig_ref = 'image 7' 같은 이름."""
    hit = raised_fingers(analysis, fingers)
    if not hit or not orig_ref:
        return ""
    return SCENE_ORNAMENT_SOURCE_EN.format(o=orig_ref.replace("image ", ""), fingers=_nails_of(hit), worn=worn_ref)


def ornament_guide_source_text(analysis, fingers, n_img):
    """동그란 사진(방향 고정): 입체 장식 부분만 모양 출처 = 팁 사진 + 원본 세트 사진 (이미지 n_img). 장식이 없으면 ''"""
    hit = raised_fingers(analysis, fingers)
    return GUIDE_ORNAMENT_SOURCE_EN.format(o=n_img, fingers=_nails_of(hit)) if hit else ""


# luna 설명의 '반투명 리본' 같은 말은 '비치는 평면 무늬'로 그려지기 쉬워요 -> 입체 장식 이름 앞에서만 '두꺼운 투명 레진'으로
_SOFT_ORNAMENT = re.compile(
    r"\b(?:semi-)?(?:translucent|see-through|sheer|jelly(?:-like)?)\s+((?:[a-z-]+\s+){0,3}?"
    r"(?:bows?|ribbons?|charms?|characters?|figures?|hearts?|stars?|beads?|pearls?|stones?|rhinestones?|crystals?|"
    r"gems?|ornaments?|pieces?))\b", re.IGNORECASE)


def solid_words(text):
    """입체 장식을 '반투명'으로 적은 부분만 '두꺼운 투명 3D 레진'으로 바꿔요 (바탕 색 'sheer pink base' 등은 그대로)."""
    return _SOFT_ORNAMENT.sub(lambda m: "thick clear 3D resin " + m.group(1), text or "")


def character_dir_text(analysis, fingers):
    hs = (analysis or {}).get("tip_char_dirs") or []
    lines = [hs[f - 1] for f in (fingers or []) if 1 <= f <= len(hs) and hs[f - 1]]
    if not lines:
        return ""
    return (" CHARACTER DIRECTION (measured on the tip photos): " + " | ".join(lines) + ". Keep every character, "
            "face or figure turned exactly like this relative to its nail - same end of the nail, same angle - even "
            "if it then looks sideways or upside down to the viewer. Never rotate it upright, never move it to the "
            "other end of the nail and never redraw it in another pose.")


def _layout_final(items, up):
    """luna 가 본 팁 디자인 배치(사진 위쪽 끝부터 %) -> 최종 팁 방향 기준 (손톱 끝 = 0%, 뿌리 = 100%).
    사진이 상하 뒤집히면(up=False) 위아래 % 도 뒤집어요. 팁 사진은 마지막에 좌우도 되돌려서(= 팁마다 180도 돌리기,
    tip_crop.unmirror_tips) 디자인이 거울상이 되지 않게 하므로 왼쪽 / 오른쪽도 바꿔요."""
    lr = {"left": "right", "right": "left"}
    out = []
    for it in items or []:
        try:
            a, b = sorted((max(0.0, min(100.0, float(it.get("start_pct", it.get("from_top", 0))))),
                           max(0.0, min(100.0, float(it.get("end_pct", it.get("to_top", 100)))))))
        except (TypeError, ValueError):
            continue
        if not up:
            a, b = 100.0 - b, 100.0 - a
        hd = it.get("head") or "none"
        if not up and hd in ("top", "bottom"):                     # 상하 거울 뒤집기 -> 머리 위아래도 뒤집혀요
            hd = "bottom" if hd == "top" else "top"
        side = it.get("side") or "center"
        if not up:                                                  # 팁마다 180도 = 좌우도 바뀌어요
            hd, side = lr.get(hd, hd), lr.get(side, side)
        out.append({"what": str(it.get("what") or "").strip()[:80], "kind": it.get("kind") or "other",
                    "fe": a, "fe_end": b, "side": side, "head": hd})
    return out
