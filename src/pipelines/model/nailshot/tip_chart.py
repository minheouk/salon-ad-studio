"""팁 배정표 그림."""
from nailshot.config import FINGER_LABELS_EN, FINGER_LABELS_KO
from nailshot.images import _label_font
from nailshot.paste import tip_flat


def tip_chart(tips, korean=False, height=420, fingers=None, mirror=False):
    """팁 사진들을 왼쪽부터 나란히 + 아래에 '1 THUMB' 같은 손가락 이름 -> 손가락 배정표 한 장.
    fingers: 팁마다 손가락 번호 [1=엄지 ... 5=새끼] (None = 1번부터 차례대로)
    mirror: True(왼손) = 손 모양처럼 거울 배치 - 왼쪽부터 새끼 · 약지 · 중지 · 검지 · 엄지 (팁 사진은 뒤집지 않아요)"""
    from PIL import Image, ImageDraw
    if not tips:
        return None
    fingers = list(fingers or range(1, len(tips) + 1))
    if mirror:
        tips, fingers = list(reversed(tips)), list(reversed(fingers))
    labels = FINGER_LABELS_KO if korean else FINGER_LABELS_EN
    sc = [tip_flat(t).resize((max(1, round(t.width * height / t.height)), height), Image.LANCZOS) for t in tips]
    gap, lab_h = 24, height // 6
    W = sum(t.width for t in sc) + gap * (len(sc) + 1)
    chart = Image.new("RGB", (W, height + lab_h + gap * 2), (255, 255, 255))
    d = ImageDraw.Draw(chart)
    font = _label_font(int(lab_h * 0.6), korean)
    x = gap
    for k, t in enumerate(sc):
        chart.paste(t, (x, gap))
        d.rectangle((x - 2, gap - 2, x + t.width + 1, gap + height + 1), outline=(200, 190, 205), width=2)
        j = (fingers[k] - 1) if fingers and k < len(fingers) else k
        txt = labels[j] if j < len(labels) else str(j + 1)
        tw = d.textlength(txt, font=font)
        d.text((x + (t.width - tw) / 2, gap + height + lab_h * 0.2), txt, fill=(40, 30, 45), font=font)
        x += t.width + gap
    return chart
