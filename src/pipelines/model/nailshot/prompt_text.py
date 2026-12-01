"""이미지 모델 지시문을 상황에 맞게 조립하는 함수들 (뾰족한 팁 · 엄지 · 끝 모양 · 원본 비율 · 자연스러움)."""
from PIL import Image

from nailshot.config import DEFAULTS, FINGERS
from nailshot.images import png_bytes
from nailshot.prompts_image import NAIL_ART_KEEP_EN, ORIGINAL_LOW_EN, ORIGINAL_MID_EN, ORIGINAL_SET_EN, POINTED_EN, POINTED_THUMB_EN, SCENE_EXACT_EN, SCENE_NATURAL_HIGH_EN, SCENE_NATURAL_MID_EN, SCENE_OBJ, SCENE_REF_GUIDE_EN, SCENE_REF_ORIGINAL_EN, SCENE_STRICT_EN, THUMB_FREE_EN, TIP_SHAPE_EN


# 뾰족한 팁(스틸레토 · 아몬드): 길고 가늘어서 방향이 조금만 틀어져도 끝이 크게 빗나가요
#   -> luna 가 손가락마다 큐티클 · 방향을 다시 봐서 위치를 고치고, 길이 상한을 늘리고, Image-2 에 모양 · 위치 보정을 더 맡겨요
POINTED_SHAPES = ("stiletto", "almond")
POINTED_LEN_RANGE = (0.6, 1.8)        # 뾰족한 팁은 레퍼런스 손톱의 1.8배까지 길게 (보통 1.35배)
POINTED_MAX_TURN = 25                 # luna 보정: 방향은 이 각도(도)까지만
POINTED_MAX_SHIFT = 0.35              # luna 보정: 큐티클 위치는 손톱 폭의 이 배까지만 옮겨요
POINTED_MIN_TURN = 8                  # luna 좌표는 손톱 폭의 0.1~0.3배쯤 흔들려요 -> 이보다 작은 회전과
POINTED_MIN_SHIFT = 0.3               #   이보다 작은 이동만 있으면 손으로 찍은 JSON 위치가 더 정확해서 그대로 둬요


def is_pointed(analysis):
    return (analysis or {}).get("nail_shape") in POINTED_SHAPES


# 엄지는 모델이 다른 손가락보다 더 많이 관여해서 다시 그려요 (모든 팁 모양)
THUMB_PASTE_ALPHA = 0.45     # 모델에 보내는 대략 얹은 사진에서 엄지 팁의 진하기 (1 = 다른 손가락처럼 그대로, 낮을수록 '힌트'만)


def thumb_soft(fingers):
    """모델이 다시 그리는 사진에 팁을 얹을 때 엄지만 흐리게 -> {1: 진하기} 또는 None."""
    return {1: THUMB_PASTE_ALPHA} if 1 in (fingers or []) else None


def thumb_text(analysis, fingers=None):
    """프롬프트용: 엄지를 더 자유롭게 다시 그리라는 지시 (뾰족한 세트는 pointed_text 의 엄지 지시가 대신해요)."""
    if is_pointed(analysis) or not (fingers is None or 1 in fingers):
        return ""
    return THUMB_FREE_EN


def pointed_text(analysis, fingers=None):
    if not is_pointed(analysis):
        return thumb_text(analysis, fingers)
    s = POINTED_EN.format(shape=(analysis or {}).get("nail_shape", "").upper())
    return s + (POINTED_THUMB_EN if fingers is None or 1 in fingers else "")


def tip_shape_text(analysis, tips):
    """세트 팁의 끝 모양을 이름 + 설명으로 모든 손톱에 똑같이 못 박는 프롬프트 문장 (장면 사진 · 동그란 사진 모두)."""
    s = (analysis or {}).get("nail_shape")         # luna 가 팁 사진을 보고 고른 모양 (프로그램 추정은 부정확해서 안 써요)
    if s not in TIP_SHAPE_EN:
        return (" FREE-EDGE SHAPE: copy the free-edge outline of each tip image exactly (the same corners, curve or "
                "point, and the same length) - do not round off, square off, point, file or shorten any nail "
                "differently from its tip.")
    return (f" FREE-EDGE SHAPE (read from the tip photos, the SAME on every nail): {TIP_SHAPE_EN[s]}. Every nail in "
            "this photo must end in exactly this free-edge shape and keep the tip's length - copy the outline of each "
            "tip image; do not round off, square off, point, file or shorten any nail differently from the tips, and "
            "do not mix shapes between fingers.")


def _banner_pct(settings, key):
    """settings.yaml banner.<key> (0~100) -> 0~1. 숫자가 아니면 기본값"""
    try:
        v = float(settings["banner"][key])
    except (TypeError, ValueError):
        v = float(DEFAULTS["banner"][key])
    return max(0.0, min(100.0, v)) / 100.0


def guide_orig_ratio(settings):
    """동그란 사진을 그릴 때 [올린 원본 사진] 을 따르는 비율 0~1 (나머지 = 엄지~새끼로 나눈 팁)."""
    return _banner_pct(settings, "guide_original_ratio")


def orig_ratio(settings):
    """레퍼런스 장면을 그릴 때 [올린 원본 사진] 을 따르는 비율 0~1 (나머지 = 동그란 사진)."""
    return _banner_pct(settings, "original_ratio")


def original_set_text(n, ratio):
    """원본 비중(0~1)에 맞는 프롬프트 문장 + 비중 안내. 0 이면 ''."""
    if ratio <= 0:
        return ""
    body = (ORIGINAL_SET_EN if ratio >= 0.67 else ORIGINAL_MID_EN if ratio >= 0.34 else ORIGINAL_LOW_EN).format(n=n)
    pct = int(round(ratio * 100))
    return body + (f" WEIGHTING: rely about {pct}% on the original photo (image {n}) and {100 - pct}% on the program's "
                   f"cut-outs for each nail's appearance.")


def rough_soft(fingers, ratio=None):
    """모델이 다시 그릴 사진에 팁을 얹을 때 손가락마다 진하기 -> {손가락: 진하기} (엄지는 더 흐리게).
    ratio(원본 비중 0~1)가 클수록 잘라낸 팁을 흐리게 얹어요: 0 -> 그대로(1.0), 100% -> 0.3. 원본을 안 보내면 엄지만."""
    r = 0.43 if ratio is None else ratio
    if r <= 0:
        return thumb_soft(fingers)
    a = max(0.3, min(1.0, 1.0 - 0.7 * r))
    sf = {k: a for k in (fingers or [])}
    for k, v in (thumb_soft(fingers) or {}).items():
        sf[k] = min(sf.get(k, 1.0), v)
    return sf or None


def original_set_image(design, ratio=1.0):
    """Image-2 에 보낼 팁 세트 원본 사진 (긴 쪽 1536px 까지) -> (파일 이름, PNG 바이트, 형식) 또는 None (원본 비중 0 이면 안 보내요)."""
    if design is None or ratio <= 0:
        return None
    d = design.convert("RGB").copy()
    d.thumbnail((1536, 1536), Image.LANCZOS)
    return ("original_tip_set.png", png_bytes(d), "image/png")


def natural_level(settings):
    """레퍼런스 장면 사진에 네일을 얼마나 자연스럽게(vs 정확히 복사) 입힐지 0~1."""
    return _banner_pct(settings, "natural_level")


def scene_natural_prompt(prompt, level, exact_extra=False):
    """장면 프롬프트를 자연스러움 레벨에 맞게: 0~33 = 그대로(정확히 복사), 34~66 = 균형, 67~100 = 자연스러움 최우선
    (엄격한 '디자인을 단순화 · 변경 금지' 문장을 빼요)."""
    if level < 0.34:
        return prompt + (SCENE_EXACT_EN if exact_extra else "")
    if level >= 0.67:
        prompt = prompt.replace(SCENE_STRICT_EN, "").replace(NAIL_ART_KEEP_EN, "")
        return prompt + SCENE_NATURAL_HIGH_EN
    return prompt + SCENE_NATURAL_MID_EN


def scene_ref_text(g, o, side, nat):
    """장면 프롬프트의 참고 사진 설명 + 비율. g/o = 동그란 사진 / 원본 사진의 이미지 번호 (안 보내면 None)."""
    t = (SCENE_REF_GUIDE_EN.format(g=g, side=side) if g else "") + (SCENE_REF_ORIGINAL_EN.format(o=o) if o else "")
    if g and o:
        pg = int(round(nat * 100))
        t += (f"WEIGHTING: for each nail's appearance rely about {pg}% on the worn example (image {g}) and "
              f"{100 - pg}% on the original photo (image {o}); which finger gets which tip is the same in both.")
    elif g:
        t += f"Image {g} is the only design source."
    else:
        t += f"Image {o} is the only design source: tip 1 goes on the thumb ... tip 5 on the little finger."
    return t


def scene_fingers_text(fingers, analysis=None, g=None, o=None):
    """장면에 보이는 손가락 이름 + (안 보이는 손가락이 있으면) 그 손가락 디자인을 쓰지 말라는 문장.
    안 보이는 손가락이 있을 때 Image-2 가 동그란 사진의 '위치'로 맞추다 엄지 디자인을 새끼에 넣는 일이 있어서,
    보이는 손가락마다 팁 번호를, 빠지는 팁은 luna 설명(tips_en)으로 어떤 디자인인지 짚어 줘요 (구별용, 그리는 데는 안 씀)."""
    names = ", ".join(FINGERS[k - 1] for k in fingers)
    gone = [k for k in range(1, 6) if k not in fingers]
    if not gone:
        return names, ""
    tips = [str(t).strip().rstrip(".") for t in ((analysis or {}).get("tips_en") or []) if str(t).strip()]
    desc = lambda k: (f" ({tips[k - 1][:90]})" if len(tips) >= 5 and k <= len(tips) else "")
    skip = "; ".join(f"the {FINGERS[k - 1]}'s tip" + (f" = tip {k} in image {o}" if o else "") + desc(k) for k in gone)
    keep = "; ".join(f"{FINGERS[k - 1]} = tip {k}" + (f" in image {o}" if o else "")
                     + (" (the rightmost tip)" if k == 5 and o else "") for k in fingers)
    return names, (f" (not in this photo: {', '.join(FINGERS[k - 1] for k in gone)}). HIDDEN FINGER RULE: {skip} - "
                   f"is NOT used: its design must appear on NO nail of image 1, not even on a finger that sits where "
                   f"it sits in the worn example. Each visible finger keeps its own tip: {keep}. Match by finger "
                   f"identity, never by position (e.g. the lowest nail in the worn example may be the thumb, while "
                   f"the lowest nail in image 1 is the little finger)")


def guide_natural_level(settings):
    """동그란 사진에 네일을 얼마나 자연스럽게(vs 정확히 복사) 입힐지 0~1.
    0~33 = 정확히 복사, 34~66 = 균형, 67~100 = 자연스러움 최우선."""
    return _banner_pct(settings, "guide_natural_level")


def scene_object(category):
    for k, v in SCENE_OBJ.items():
        if k in (category or ""):
            return v
    return ("a drink or an object", "drink or the liquid in the object")
