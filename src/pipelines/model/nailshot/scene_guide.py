"""장면 프롬프트용 손가락 지도 · 팁 길이 · 손가락 위치 가이드 그림."""
import math

from nailshot.config import FINGERS
from nailshot.geometry import box_part, geo_points
from nailshot.paste import _nail_box
from nailshot.prompt_text import SAME_DESIGN_RULE_EN
from nailshot.tip_clean import tip_check

GUIDE_FINGER_CROPS = True    # 장면 생성 때 동그란 사진을 손가락별로 잘라 '이건 엄지 손톱' 처럼 이름 붙여 따로 보내요


def _where_word(x, y):
    """사진 비율 좌표 -> 'upper-left' 같은 대략적인 자리 이름."""
    v = "upper" if y < 0.36 else "lower" if y > 0.64 else "middle"
    h = "left" if x < 0.36 else "right" if x > 0.64 else "center"
    return "center" if v == "middle" and h == "center" else f"{v}-{h}" if v != "middle" else f"middle-{h}"


def _geo_center(g):
    pts = geo_points(g)
    return sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)


PRETURN_ORIG_EN = (
    " DIRECTION SOURCE: the original tip-set photo shows every tip standing upright (free edge at the top) - use it "
    "ONLY for colors and details, NEVER for which way a design lies on a nail. Which end of each design goes to the "
    "fingertip comes ONLY from the per-finger tip images, which are already turned to their nail.")


SCENE_PRETURN = True   # 장면에 보내는 손가락별 팁 사진 · 동그란 사진 조각을 장면 손톱 방향(nailhand JSON)대로 미리 돌려 보내요


def turn_deg(dx, dy):
    """손톱 방향 (뿌리 -> 끝, 사진 px) -> 손톱 끝이 위인 사진을 그 방향으로 돌릴 PIL rotate 각도 (반시계 +)."""
    import math
    return -math.degrees(math.atan2(dx, -dy))


def turn_image(im, deg, fill=(245, 245, 245)):
    """사진을 deg 만큼 (PIL 반시계 +) 돌려요 (잘리지 않게 넓혀서)."""
    from PIL import Image
    if abs(deg) < 1:
        return im
    return im.convert("RGB").rotate(deg, resample=Image.BICUBIC, expand=True, fillcolor=fill)


def scene_dirs(geos, fingers, W, H):
    """장면(이미지 1) 손가락마다 손톱 방향 (dx, dy) px - 첫 번째로 그 손가락이 있는 손 기준."""
    out = {}
    for geo in geos or []:
        for k in fingers:
            g = (geo or {}).get(k)
            if g and k not in out:
                dx, dy = (g["tip"][0] - g["base"][0]) * W, (g["tip"][1] - g["base"][1]) * H
                if abs(dx) + abs(dy) >= 1:
                    out[k] = (dx, dy)
    return out


HIDE_GREY = (196, 196, 196)     # 장면에 없는 손가락을 지운 자리 색 (동그란 사진 · 원본 세트 사진)
HIDE_TIP_GROW = 0.8             # 동그란 사진의 팁은 레퍼런스 손톱보다 길어요 -> 손톱 끝 쪽으로 이만큼(손톱 길이 배) 더 덮어요


def hide_fingers(img, geo, fingers):
    """동그란 사진에서 장면(레퍼런스 JSON)에 안 보이는 손가락의 손톱을 회색으로 덮은 복사본.
    자리 = 동그란 사진 JSON(reference/hand_fingers.json)의 tip · base · w. 장면 모델이 그 디자인을
    다른 손가락에 옮겨 그리지 않게 해요 (예: 엄지가 없는 장면인데 엄지 캐릭터가 검지에 들어감). 덮을 게 없으면 그대로."""
    from PIL import Image, ImageDraw, ImageFilter
    W, H = img.size
    m = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(m)
    hit = False
    for k in fingers:
        g = (geo or {}).get(k)
        if not g:
            continue
        bx, by = g["base"][0] * W, g["base"][1] * H
        tx, ty = g["tip"][0] * W, g["tip"][1] * H
        ln = math.hypot(tx - bx, ty - by)
        if ln < 2:
            continue
        ux, uy = (tx - bx) / ln, (ty - by) / ln
        wd = max(float(g.get("w") or 0) * W, 0.55 * ln) * 1.35
        a0, a1 = -0.2 * ln, (1 + HIDE_TIP_GROW) * ln          # 뿌리 조금 뒤 ~ 늘어난 팁 끝
        steps = 24
        half = (a1 - a0) / 2
        cx, cy = bx + ux * (a0 + half), by + uy * (a0 + half)
        pts = []
        for i in range(steps * 2):
            t = math.pi * i / steps
            a, b = half * math.cos(t), wd / 2 * math.sin(t)
            pts.append((cx + ux * a - uy * b, cy + uy * a + ux * b))
        d.polygon(pts, fill=255)
        hit = True
    if not hit:
        return img
    m = m.filter(ImageFilter.GaussianBlur(max(1.5, W / 400.0)))
    return Image.composite(Image.new("RGB", (W, H), HIDE_GREY), img.convert("RGB"), m)


HIDDEN_REFS_EN = (
    " GREYED-OUT BLANKS: the {fingers} {verb} not in image 1, so {parts} {verb2} covered with a flat grey blank on "
    "purpose. A grey blank is not a design - never paint a grey nail and never guess or bring back what was under "
    "it.{count}")


def hidden_refs_text(hidden, worn_ref, orig_ref):
    """장면 프롬프트: 동그란 사진 · 원본 세트 사진에서 회색으로 지운 손가락 설명. 지운 게 없으면 ''."""
    if not hidden or not (worn_ref or orig_ref):
        return ""
    names = [FINGERS[k - 1] for k in hidden]
    many = len(names) > 1
    pron = "their" if many else "its"
    parts = ([f"{pron} {'nails' if many else 'nail'} in the worn example ({worn_ref})"] if worn_ref else []) +             ([f"{pron} {'tips' if many else 'tip'} in {orig_ref}"] if orig_ref else [])
    count = (f" The tips in {orig_ref} are still counted from the left WITH the grey blank (tip 1 = thumb ... "
             "tip 5 = little finger)." if orig_ref else "")
    return HIDDEN_REFS_EN.format(fingers=(", ".join(names[:-1]) + " and " + names[-1]) if many else names[0],
                                 verb="are" if many else "is", parts=" and ".join(parts),
                                 verb2="are" if many or len(parts) > 1 else "is", count=count)


def guide_finger_crops(worn, guide_geo, fingers):
    """동그란 사진(참조용 손에 팁 씌운 사진)에서 손가락마다 손톱 부분만 정사각형으로 잘라요.
    자리 = reference/ JSON 으로 읽은 guide['geo'] (사진 비율). -> [(손가락 번호, 사진)] (JSON 에 없는 손가락은 빼요)."""
    from PIL import Image
    out = []
    for k in fingers:
        g = (guide_geo or {}).get(k)
        if not g:
            continue
        c = _nail_box(worn, {k: g}, [k], 0.3, square=True).convert("RGB")
        if c.width < 8 or c.height < 8:
            continue
        c = c.resize((384, 384), Image.LANCZOS)
        out.append((k, c))
    return out


def _pct_text(p):
    return f"{round(p[0] * 100)}% from the left, {round(p[1] * 100)}% from the top"


def _scene_finger_bits(scene_geos, k, guide_n):
    """손가락 k 가 장면(이미지 1)의 어느 손톱인지 (손마다 한 줄)."""
    bits = []
    for hi, geo in enumerate(scene_geos or []):
        sg = (geo or {}).get(k)
        if not sg:
            continue
        hn = f" (hand {hi + 1})" if len(scene_geos) > 1 else ""
        if guide_n:
            bits.append(f"in image 1{hn} its nail is the one outlined and labeled "
                        f"'{GUIDE_LABEL.get(k, k)}' in image {guide_n}")
        else:
            c = _geo_center(sg)
            bits.append(f"in image 1{hn} its nail is at the {_where_word(*c)} ({_pct_text(c)})")
    return bits


def finger_map_text(scene_geos, guide_geo, fingers, g=None, crops=None, guide_n=None):
    """프롬프트용 손가락 지도: 장면(이미지 1)과 동그란 사진(이미지 g)에서 손가락마다 손톱이 어디 있는지를
    JSON 좌표(nailhand/ · reference/ 의 nail_positions · hand_fingers · thumb_visible · hand_side.json)로 알려 줘요.
    그림 속 위치가 아니라 '어느 손가락인지'로 짝을 맞추게 하려고요. crops = {손가락: 이미지 번호} (손가락별로 자른 사진).
    guide_n = 손톱 윤곽 · 라벨 가이드 그림의 이미지 번호 -> 숫자 좌표를 빼고 '라벨이 X 인 손톱' 으로 말해요."""
    parts = []
    for k in fingers:
        bits = _scene_finger_bits(scene_geos, k, guide_n)
        gg = (guide_geo or {}).get(k) if g else None
        if gg and not (guide_n and crops and k in crops):     # 가이드 그림 + 손가락별 조각이 있으면 자리 설명은 필요 없어요
            c = _geo_center(gg)
            bits.append(f"in image {g} its nail is at the {_where_word(*c)}"
                        + ("" if guide_n else f" ({_pct_text(c)})"))
        if crops and k in crops:
            mark = "" if g else f", marked '{GUIDE_LABEL.get(k, k)}' in its corner"
            bits.append(f"image {crops[k]} is a close-up of exactly this finger's worn nail{mark} (use only the nail "
                        f"in its CENTER; parts of neighbouring nails at its edges belong to other fingers)")
        if bits:
            parts.append(f"{FINGERS[k - 1].upper()}: " + ", ".join(bits))
    if not parts:
        return ""
    if crops and not g:                # 동그란 사진 전체 없이 손가락별 조각만: 글자로 짝
        return (" FINGER MAP (measured from hand-annotated data for each photo, not guessed): " + "; ".join(parts)
                + ". Each close-up goes ONLY onto the nail with the SAME letter in the nail guide - never pair them by "
                "image order or by where a nail sits in a picture. " + SAME_DESIGN_RULE_EN)
    return (" FINGER MAP (measured, not guessed - the finger names come from hand-annotated data for each photo): "
            + "; ".join(parts) + ". Use this map to pair the nails: the nail at a finger's position in image "
            + (f"{g} " if g else "the reference ") + "goes ONLY onto the nail at the SAME finger's position in image 1. "
            "Never pair nails by their order or position in the picture (top / bottom / left / right differ between "
            "the photos). " + SAME_DESIGN_RULE_EN)


SCENE_TIP_IMAGES = True      # 장면 생성 때 손가락별로 잘라 세운 원본 팁 사진도 '엄지 팁 · 검지 팁 ...' 이름을 붙여 보내요


                             #   (디자인 디테일의 기준 - 동그란 사진은 다시 그린 그림이라 디테일이 빠질 수 있어서)
                             #   settings.yaml banner.scene_tip_images 로 끌 수 있어요
SCENE_TIP_LENGTH = True      # 장면 프롬프트에 손가락마다 팁 길이(길이/폭)로 계산한 '손톱 끝이 와야 할 자리'를 숫자로 넣어요

TIP_DETAIL_EN = (
    " DESIGN DETAIL SOURCE: {names}. Each is the program's cut-out of that finger's tip from the ORIGINAL photo, upright "
    "(free edge at the top, cuticle end at the bottom). These are the exact designs: copy from them every motif and its "
    "count, size and position along the nail - lines of pearls or studs, charms, gems, French tips, leopard spots, "
    "lace, letters and swirls - and the base color and finish. WHICH FINGER GETS WHICH DESIGN is decided ONLY by these "
    "tip images: each finger wears exactly the design of its own tip image above. The worn example{worn} and its "
    "close-ups are only a re-drawn preview - use them for where each nail sits and how a worn nail looks (shape, "
    "light, curvature). The preview can be wrong: if a finger there shows another finger's design, a repeated design "
    "or missing details (a missing pearl line, simplified lace, different spots, a flattened charm), ignore that and "
    "follow that finger's own tip image."
)


SCENE_DESIGN_FROM_GUIDE = True   # 레퍼런스 장면 = 동그란 사진만: 동그란 사진 JSON 과 장면 JSON 으로 엄지 ~ 새끼를 짝 맞춰
                                 #   손가락마다 조각을 장면 손톱 방향대로 돌려 보내요. 원본 사진(팁 · 세트)은 아예 안 보내고,
                                 #   원본 팁에서 읽은 디자인 글(모양 이름 · 무늬 구간 · 캐릭터 방향 · 장식 설명)도 안 넣어요.
                                 #   원본 참고는 동그란 사진을 만들 때만 (guide_original_ratio · guide_ornament_original_ratio).
                                 #   False = 예전처럼 원본 팁 사진이 디자인 기준 (settings.yaml banner.scene_design_from_guide)

GUIDE_ONLY_EN = (
    " DESIGN SOURCE - THE LABELED CLOSE-UPS ONLY: every nail design in the result comes from the per-finger close-ups "
    "(FINGER MAP above), finger by finger: copy each finger's nail exactly as it looks in ITS OWN close-up - base color, "
    "finish, translucency, line art, patterns, and every bead, rhinestone, pearl, charm or 3D character with its "
    "shape, count, size and position along the nail. Do not invent, simplify or move any detail, and never take a "
    "design from a different finger.")

GUIDE_SHAPE_EN = (
    " NAIL SHAPE: give every nail the same free-edge shape as its nail in the worn example close-up (round, oval, "
    "square or pointed exactly as drawn there) - do not round off, square off, point or file any nail differently.")


CLOSEUPS_REF_EN = (
    "The new nail designs come from close-ups of this SAME tip set already worn on another {side} hand: each close-up "
    "shows exactly ONE finger's worn nail in its center, marked with that finger's letter in its corner ({letters} - "
    "the same letters as the nail guide), and is already turned to the direction of that nail in image 1. There are "
    "exactly {n} close-ups for exactly {n} labeled nails: every labeled nail gets the one close-up with its letter "
    "and every close-up is used exactly once. The close-up marked {example} goes ONLY onto the nail labeled "
    "{example} in the nail guide, and so on - pair them by letter, never by order or position (the nails sit in a "
    "different order from top to bottom in each photo).{thumb} Copy only the nail, never the hand, skin, letter or "
    "background of a close-up. ")

# 엄지는 장면마다 자리가 크게 달라요 (컵 위로 접혀 맨 위 · 옆으로 누워 맨 아래 ...). 위에서부터 차례로 짝 맞추면 한 칸씩 밀려요
CLOSEUP_THUMB_EN = (
    " The thumb counts too: the close-up marked T goes onto the nail labeled T even when that thumb nail is small, "
    "tucked, turned sideways or sits at the very top or bottom of image 1 - never skip it, never give the thumb "
    "another finger's design.")


def closeup_letters(crops):
    """보낸 확대 사진의 글자 안내 (T thumb, I index, ...) - 실제로 보낸 손가락만. 예전에는 I · M · R · L 만 적혀 있어
    엄지가 보이는 장면에서 T 조각이 설명에 없어, 모델이 위에서부터 차례로 짝 맞추다 한 칸씩 밀렸어요."""
    return ", ".join(f"{GUIDE_LABEL[k]} {FINGERS[k - 1].split()[0]}" for k in sorted(crops))


def closeups_ref_text(side, crops):
    """장면 프롬프트: 손가락별 확대 사진 소개 (crops = {손가락: 이미지 번호})."""
    ks = sorted(crops)
    example = GUIDE_LABEL[next((k for k in ks if k != 1), ks[0])]
    return CLOSEUPS_REF_EN.format(side=side, letters=closeup_letters(crops), n=len(ks), example=example,
                                  thumb=CLOSEUP_THUMB_EN if 1 in crops else "")


def closeup_fingers_text(fingers, crops):
    """장면에 보이는 손가락 + 손가락마다 자기 확대 사진 번호 (동그란 사진 전체는 안 보낼 때)."""
    names = ", ".join(FINGERS[k - 1] for k in fingers)
    gone = [FINGERS[k - 1] for k in range(1, 6) if k not in fingers]
    own = "; ".join(f"{FINGERS[k - 1]} = image {crops[k]} (marked {GUIDE_LABEL[k]})" for k in fingers if k in crops)
    return names, ((f" (not in this photo: {', '.join(gone)} - no design for it)" if gone else "")
                   + f". Each finger wears ONLY its own close-up: {own}")


def mark_closeup(img, k):
    """손가락별 확대 사진 귀퉁이에 가이드 그림과 같은 글자(T · I · M · R · L)를 붙여요."""
    from PIL import ImageDraw
    out = img.convert("RGB").copy()
    d = ImageDraw.Draw(out)
    font = _guide_font(max(18, out.width // 9))
    lw = max(2, out.width // 128)
    d.text((out.width // 24, out.height // 32), GUIDE_LABEL.get(k, str(k)), font=font, fill=GUIDE_COLOR,
           stroke_width=lw, stroke_fill=(255, 255, 255))
    return out


def scene_tip_detail_text(idx, worn_refs="", turned=False):
    """손가락별 원본 팁 사진 안내. idx = {손가락: 이미지 번호}. turned = 장면 손톱 방향대로 미리 돌려 보냈어요."""
    if not idx:
        return ""
    names = "; ".join(f"image {i} = the {FINGERS[k - 1]}'s tip" for k, i in idx.items())
    t = TIP_DETAIL_EN.format(names=names, worn=worn_refs)
    if turned:
        t = t.replace("upright (free edge at the top, cuticle end at the bottom)",
                      "ALREADY TURNED to the exact direction of that finger's nail in image 1 (its free edge points the "
                      "same way as that nail's fingertip end; the close-ups of the worn example are turned the same way)")
    return t


def tip_end_points(geos, fingers, tips, W, H):
    """손가락마다 팁 길이(잘라 세운 팁의 길이/폭)로 '손톱 끝이 와야 할 자리'를 계산해요.
    geos = 장면 손톱 자리(nailhand JSON, 이미지 1 비율), tips = fingers 와 같은 순서의 팁 사진, W/H = 이미지 1 픽셀.
    -> [{"hand": 손 번호, "finger": 손가락, "asp": 팁 길이/폭, "end": (x, y) 비율, "x_now": 지금 손톱 대비 배수}]"""
    import math
    out = []
    for k, t in zip(fingers, tips or []):
        chk = tip_check(t) if t is not None else None
        asp = float(chk["aspect"]) if chk and chk.get("aspect") else None
        if asp is None and t is not None and t.mode == "RGBA":       # 마스크 정보가 없으면 투명도로 재요
            bb = t.getchannel("A").point(lambda v: 255 if v > 128 else 0).getbbox()
            if bb and bb[2] - bb[0] > 4:
                asp = (bb[3] - bb[1]) / (bb[2] - bb[0])
        if not asp or not (1.0 <= asp <= 6.0):
            continue
        for hi, geo in enumerate(geos or []):
            g = (geo or {}).get(k)
            if not g or not g.get("w") or box_part(g):        # 옆모습(일부만 보이는) 손톱은 길이를 못 재요
                continue
            bx, by = g["base"][0] * W, g["base"][1] * H
            dx, dy = g["tip"][0] * W - bx, g["tip"][1] * H - by
            now = math.hypot(dx, dy)
            if now < 2:
                continue
            want = g["w"] * W * asp                         # 팁 길이 = 손톱 폭 x (팁 길이/폭)
            want = min(max(want, 0.8 * now), 3.0 * now)     # JSON 폭이 어긋나도 터무니없이 길거나 짧지 않게
            ex, ey = (bx + dx / now * want) / W, (by + dy / now * want) / H
            out.append({"hand": hi, "finger": k, "asp": asp, "x_now": want / now,
                        "end": (min(1.0, max(0.0, ex)), min(1.0, max(0.0, ey)))})
    return out


def tip_length_text(geos, fingers, tips, W, H, guide_n=None, ends=None):
    """손가락마다 '손톱 끝이 와야 할 자리'를 프롬프트로 알려 줘요.
    guide_n = 가이드 그림(손톱 윤곽 + 끝점)의 이미지 번호 -> 숫자 좌표 대신 '그 점까지' 로 말해요."""
    ends = tip_end_points(geos, fingers, tips, W, H) if ends is None else ends
    if not ends:
        return ""
    multi = len(geos or []) > 1
    hand = lambda e: f" (hand {e['hand'] + 1})" if multi else ""
    if guide_n:
        parts = [f"{FINGERS[e['finger'] - 1]}{hand(e)}: up to its dot (about {e['x_now']:.1f}x the length of the "
                 f"nail now)" for e in ends]
        return (f" NAIL LENGTH PER FINGER: in image {guide_n} each nail's free edge must end exactly at its dot "
                "(measured from each tip's length-to-width ratio, from this finger's cuticle along its direction): "
                + "; ".join(parts) + ". Make every nail exactly this long - do not shorten the tips to the hand's old "
                "nail length and do not make them longer; repaint whatever is behind a longer nail.")
    parts = [f"{FINGERS[e['finger'] - 1]}{hand(e)}: about {e['asp']:.1f}x as long as wide, so its free edge ends near "
             f"{round(e['end'][0] * 100)}% from the left, {round(e['end'][1] * 100)}% from the top (about "
             f"{e['x_now']:.1f}x the length of the nail now)" for e in ends]
    return (" NAIL LENGTH PER FINGER (measured from each tip's length-to-width ratio, from this finger's cuticle along "
            "its direction): " + "; ".join(parts) + ". Make every nail exactly this long - do not shorten the tips to "
            "the hand's old nail length and do not make them longer; repaint whatever is behind a longer nail.")


# 손가락 위치는 숫자 대신 그림으로: 장면 사진 위에 손톱 윤곽 + T/I/M/R/L 라벨 + 끝점을 그린 가이드 그림을 함께 보내요
#   settings.yaml banner.scene_guide_image: false 면 예전처럼 숫자 좌표(% from the left ...)로 알려 줘요
SCENE_GUIDE_SCALE = 0.5      # 가이드 그림은 윤곽 · 라벨 · 점뿐이라 장면의 이 배율로 작게 보내요 (입력 토큰 = 비용 줄이기)


                             #   settings.yaml banner.scene_guide_scale (0.25~1.0, 1.0 = 장면과 같은 크기)
SCENE_GUIDE_IMAGE = True

GUIDE_LABEL = {1: "T", 2: "I", 3: "M", 4: "R", 5: "L"}

GUIDE_COLOR = (255, 0, 110)

NAIL_GUIDE_EN = (
    " NAIL GUIDE: image {n} is image 1 with every nail to paint outlined and labeled (T thumb, I index, M middle, "
    "R ring, L little) - the outline is that finger's nail, where its new nail starts at the cuticle; a dot marks "
    "where that nail's free edge must end (the thin line from the outline to the dot is the extension). Use image {n} "
    "to know which nail is which finger and how long it gets. It is only a map: never draw its outlines, letters, "
    "dots or lines in the result.")


def _guide_font(size):
    from PIL import ImageFont
    for name in ("arialbd.ttf", "segoeuib.ttf", "arial.ttf", "DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size)
    except TypeError:
        return ImageFont.load_default()


def nail_guide_image(img, geos, fingers, ends=None):
    """장면 사진 + 손톱 자리(luna 가 고친 뒤의 geo, 이미지 비율) -> 손톱 윤곽 · 라벨 · 끝점을 그린 가이드 그림 (못 그리면 None).
    윤곽 = box.corners (hand_fingers / nail_positions 상자, 없으면 tip · base · w 로 만든 직사각형)."""
    from PIL import ImageDraw
    out = img.convert("RGB").copy()
    W, H = out.size
    d = ImageDraw.Draw(out)
    lw = max(2, round(min(W, H) / 220))
    font = _guide_font(max(16, round(min(W, H) / 24)))
    end_of = {(e["hand"], e["finger"]): e["end"] for e in (ends or [])}
    drawn = 0
    for hi, geo in enumerate(geos or []):
        for k in fingers:
            g = (geo or {}).get(k)
            if g and _draw_guide_nail(d, g, k, end_of.get((hi, k)), W, H, lw, font):
                drawn += 1
    return out if drawn else None


def _guide_outline(g, W, H, ux, uy, L):
    """가이드 그림의 손톱 윤곽 4점 (상자가 없으면 폭으로 직사각형)."""
    corners = (g.get("box") or {}).get("corners")
    if corners and len(corners) == 4:
        return [(x * W, y * H) for x, y in corners]
    bx, by = g["base"][0] * W, g["base"][1] * H
    tx, ty = g["tip"][0] * W, g["tip"][1] * H
    hw = max(3.0, float(g.get("w") or 0) * W / 2 or L * 0.3)
    nx, ny = -uy * hw, ux * hw
    return [(bx + nx, by + ny), (bx - nx, by - ny), (tx - nx, ty - ny), (tx + nx, ty + ny)]


def _draw_guide_end(d, tx, ty, ux, uy, end, W, H, lw):
    """끝점: 손톱 끝(tip) 에서 점까지 가는 선 + 점 -> 라벨을 붙일 자리 (px, py)."""
    ex, ey = end[0] * W, end[1] * H
    if math.hypot(ex - tx, ey - ty) > lw * 2:
        d.line([(tx, ty), (ex, ey)], fill=GUIDE_COLOR, width=max(1, lw // 2))
    r = lw * 2 + 2
    d.ellipse((ex - r, ey - r, ex + r, ey + r), fill=GUIDE_COLOR, outline=(255, 255, 255), width=1)
    if (ex - tx) * ux + (ey - ty) * uy > 0:     # 끝점이 손톱 끝보다 바깥일 때만 (짧으면 라벨이 손톱을 가려요)
        return ex, ey
    return tx, ty


def _draw_guide_nail(d, g, k, end, W, H, lw, font):
    """손톱 하나의 윤곽 · 끝점 · 라벨을 그려요. 너무 짧은 손톱이면 False."""
    bx, by = g["base"][0] * W, g["base"][1] * H
    tx, ty = g["tip"][0] * W, g["tip"][1] * H
    L = math.hypot(tx - bx, ty - by)
    if L < 2:
        return False
    ux, uy = (tx - bx) / L, (ty - by) / L           # 뿌리 -> 끝 방향
    pts = _guide_outline(g, W, H, ux, uy, L)
    d.line(pts + [pts[0]], fill=GUIDE_COLOR, width=lw, joint="curve")
    px, py = _draw_guide_end(d, tx, ty, ux, uy, end, W, H, lw) if end else (tx, ty)
    # 라벨: 끝(또는 끝점) 바로 바깥, 사진 안으로
    lab = GUIDE_LABEL.get(k, str(k))
    off = font.size * 0.9
    lx, ly = px + ux * off, py + uy * off
    bb = d.textbbox((0, 0), lab, font=font, stroke_width=lw)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    lx = min(max(lx - tw / 2, 2), W - tw - 2)
    ly = min(max(ly - th / 2, 2), H - th - 2)
    d.text((lx, ly), lab, font=font, fill=GUIDE_COLOR, stroke_width=lw, stroke_fill=(255, 255, 255))
    return True
