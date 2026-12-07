"""장면 사진(nailhand) · 참조용 손(reference) 목록과 손 정보 JSON 읽기."""
import glob
import json
import os
import re
import urllib.parse

from nailshot.config import EXTS, FINGER_KEYS, GUIDE_DIR, GUIDE_INFO, NAILHAND


# ---------------------------------------------------------------------------------------------- 장면 사진 (scene)
# nailhand/<분위기 이름(키워드,키워드)>/<사진 제목-번호>.png : 손이 음료·소품을 든 완성 사진. 마스크 없이 생으로 써요.
#   ① 인식 모델이 디자인 분위기에 맞는 폴더 -> 그 안의 사진 1장을 고르고, 음료 색 · 배경을 정해요 (같은 호출)
#   ② 이미지 모델이 그 사진의 손톱을 새 디자인으로 바꾸고, 음료 색과 배경도 바꿔요 (생성 1번)
def list_scenes():
    out = []
    if not os.path.isdir(NAILHAND):
        return out
    for d in sorted(os.listdir(NAILHAND)):
        dp = os.path.join(NAILHAND, d)
        if not os.path.isdir(dp):
            continue
        m = re.match(r"^(.*?)\s*\((.*)\)\s*$", d)
        cat, kws = (m.group(1).strip(), m.group(2).strip()) if m else (d.strip(), "")
        for p in sorted(glob.glob(os.path.join(dp, "*"))):
            if os.path.isfile(p) and os.path.splitext(p)[1].lower() in EXTS:
                n = os.path.basename(p)
                title = re.sub(r"\s*-\s*\d+$", "", os.path.splitext(n)[0]).strip()
                rel = d + "/" + n
                out.append({"id": rel, "label": f"{cat} · {title}", "url": "/nailhand/" + urllib.parse.quote(rel),
                            "category": cat, "keywords": kws, "title": title})
    return out


def scene_path(scene_id):
    """장면 사진 id('폴더/파일') -> 실제 경로. nailhand 밖이나 없는 파일이면 None."""
    p = os.path.realpath(os.path.join(NAILHAND, *str(scene_id or "").replace("\\", "/").split("/")))
    root = os.path.realpath(NAILHAND)
    if not p.startswith(root + os.sep) or not os.path.isfile(p) or os.path.splitext(p)[1].lower() not in EXTS:
        return None
    return p


# 레퍼런스(nailhand) 손 정보 파일 - 서버는 읽기만 하고 절대 쓰지 않아요. 틀리면 직접 고치고 서버를 다시 켜요.
#   hand_side.json     {"폴더/사진.png": "left" | "right"}        사진의 (주된) 손이 왼손인지 오른손인지
#   thumb_visible.json {"폴더/사진.png": true | false}            엄지 손톱이 보이는지
#   hand_fingers.json  {"폴더/사진.png": {"hands": [{"side", "fingers": [{"finger", "visible", "x", "y"}]}]}}
#                      손가락별 손톱 위치 (x, y = 사진 가로·세로 0~1). 첫 번째 손이 주된 손
#   nail_positions.json {"폴더/사진.png": {"thumb" ~ "little": {"visible", "tip": [x, y], "base": [x, y], "w"}}}
#                      팁 직접 붙이기용 손톱 끝(tip) · 손톱 뿌리(base) · 폭(w, 사진 가로 비율). 주된 손에만 써요
#   겹치면 hand_side.json · thumb_visible.json 이 이겨요 (주된 손에만 적용)
REF_SIDE_FILE, REF_THUMB_FILE, REF_FINGERS_FILE = "hand_side.json", "thumb_visible.json", "hand_fingers.json"

REF_POS_FILE = "nail_positions.json"


def _parse_box(b):
    """finger_point_editor.html 이 저장한 손톱 상자 -> {"corners": ((x, y) x4), "tip_round", "base_round", "persp"} 또는 None.
    corners 둘레 순서: 뿌리쪽1, 뿌리쪽2, 끝쪽2, 끝쪽1 (사진 비율 0~1). persp = 끝쪽 폭 / 뿌리쪽 폭 (원근)."""
    import math
    if not isinstance(b, dict):
        return None
    try:
        c = tuple((float(q[0]), float(q[1])) for q in b["corners"])
        if len(c) != 4:
            return None
        area = 0.5 * abs(sum(c[i][0] * c[(i + 1) % 4][1] - c[(i + 1) % 4][0] * c[i][1] for i in range(4)))
        if area < 1e-6:
            return None
        tr = min(1.0, max(0.0, float(b.get("tip_round", 0.8))))
        br = min(1.0, max(0.0, float(b.get("base_round", 0.5))))
        tw, bw = b.get("tip_w"), b.get("base_w")
        if not (isinstance(tw, (int, float)) and isinstance(bw, (int, float)) and bw > 0):
            tw, bw = math.dist(c[3], c[2]), math.dist(c[0], c[1]) or 1.0
        vis = b.get("visible", 1.0)
        vis = min(1.0, max(0.15, float(vis))) if isinstance(vis, (int, float)) else 1.0
        return {"corners": c, "tip_round": tr, "base_round": br, "persp": float(tw) / float(bw),
                "visible": vis, "hidden_side": 1 if b.get("hidden_side") == 1 else 2}
    except (KeyError, TypeError, ValueError, IndexError):
        return None


def _geo_entry(f, fallback=None):
    """nail_positions.json 한 손가락 (없으면 hand_fingers.json 의 같은 손가락) -> {"tip", "base", "w"[, "box"]} 또는 None.
    상자(box)는 nail_positions 쪽이 먼저, 없으면 hand_fingers 쪽. w 가 없으면 상자 폭(box.w)을 써요."""
    for src in (f, fallback):
        if not isinstance(src, dict) or src.get("visible") is False:
            continue
        try:
            g = {"tip": (float(src["tip"][0]), float(src["tip"][1])),
                 "base": (float(src["base"][0]), float(src["base"][1]))}
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        b = src.get("box") if isinstance(src.get("box"), dict) else (fallback or {}).get("box")
        w = src.get("w", b.get("w") if isinstance(b, dict) else None)
        try:
            g["w"] = float(w)
        except (TypeError, ValueError):
            continue
        box = _parse_box(b)
        if box:
            g["box"] = box
        return g
    return None


def _read_json_loose(path):
    """사람이 직접 고친 JSON 을 읽기만 해요. 빠진 쉼표 · 끝의 } 는 읽을 때만 보충 (파일은 그대로). 없거나 못 읽으면 {}."""
    if not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8-sig") as f:
        t = f.read().strip()
    try:
        return json.loads(t)
    except ValueError:
        pass
    fixed = re.sub(r'("|\d|\]|\}|true|false|null)(\s*\n\s*")', r"\1,\2", t)      # 줄 끝에 빠진 쉼표
    fixed += "\n}" * max(0, fixed.count("{") - fixed.count("}"))                  # 빠진 }
    try:
        d = json.loads(fixed)
        print(f"  ! {os.path.basename(path)}: JSON 문법 오류(빠진 쉼표나 괄호)를 보충해서 읽었어요 - 파일을 고쳐 주세요")
        return d
    except ValueError as e:
        print(f"  ! {os.path.basename(path)} 를 읽지 못해서 쓰지 않아요: {e}")
        return {}


def _strip_meta(d):
    """'_' 로 시작하는 설명용 키는 빼요."""
    return {str(k): v for k, v in d.items() if not str(k).startswith("_")} if isinstance(d, dict) else {}


def _find_key(d, name):
    """사진 이름으로 값 찾기 (확장자가 달라도 같은 사진으로)."""
    if name in d:
        return d[name]
    stem = os.path.splitext(name)[0]
    return next((v for k, v in d.items() if os.path.splitext(k)[0] == stem), None)


def _find_photo(folder, name):
    """folder 안의 사진 경로 (확장자가 달라도 찾아요). 없으면 None."""
    p = os.path.join(folder, name)
    if os.path.isfile(p):
        return p
    if not os.path.isdir(folder):
        return None
    stem = os.path.splitext(name)[0]
    return next((os.path.join(folder, f) for f in os.listdir(folder)
                 if os.path.splitext(f)[0] == stem and os.path.splitext(f)[1].lower() in EXTS), None)


def _first_hand(hf):
    """hand_fingers.json 한 사진 -> 첫 번째(주된) 손 dict."""
    return ((hf or {}).get("hands") or [{}])[0] if isinstance(hf, dict) else {}


def _geo_by_finger(e, h0, hidden=(), on_bad=None):
    """nail_positions.json 한 사진(e) + hand_fingers.json 의 첫 손(h0) -> {1~5: {"tip", "base", "w"[, "box"]}}."""
    hfs = {f.get("finger"): f for f in (h0.get("fingers") or []) if isinstance(f, dict)}
    geo = {}
    for n, key in enumerate(FINGER_KEYS, 1):
        if key in hidden:
            continue
        f = e.get(key) if isinstance(e, dict) else None
        f = f if isinstance(f, dict) and f.get("visible") else None
        ge = _geo_entry(f, hfs.get(key))
        if ge:
            geo[n] = ge
        elif f and on_bad:
            on_bad(key)
    return geo


# 참조용 손 사진 (거울 잡은 손): 사진은 data/nailshot/reference/, 손 정보 JSON 은 hand_info/reference/ (읽기만)
#   레퍼런스 손이 왼손이면 banner.guide_left, 오른손이면 banner.guide_right 사진을 골라
#   손톱 자리 = nail_positions.json (같은 폴더의 hand_side · thumb_visible · hand_fingers.json 은 참고용)
#   ① 팁을 엄지~새끼 순서 · 방향대로 씌우고 (Image-2, 저렴한 품질) ② 결과 사진 빈 곳에 동그랗게 넣고
#   ③ 장면 생성 때 '낀 모습 예시'로 함께 보내요
GUIDE_POS_FILE = "nail_positions.json"       # nailhand 와 같은 형식 4개, 서버는 읽기만

GUIDE_SIDE_FILE, GUIDE_THUMB_FILE, GUIDE_FINGERS_FILE = "hand_side.json", "thumb_visible.json", "hand_fingers.json"


def _read_guide_files(info_dir):
    def rd(name):
        return _strip_meta(_read_json_loose(os.path.join(info_dir, name)))
    return rd(GUIDE_SIDE_FILE), rd(GUIDE_THUMB_FILE), rd(GUIDE_POS_FILE), rd(GUIDE_FINGERS_FILE)


def _guide_photo(name, files, photo_dir):
    """참조용 손 사진 1장 -> {"path", "geo", "side"} 또는 None."""
    side_in, thumb_in, pos_in, fing_in = files
    p = _find_photo(photo_dir, name)
    if not p:
        return None
    h0 = _first_hand(_find_key(fing_in, name))
    side = _find_key(side_in, name) or h0.get("side")
    if side not in ("left", "right"):
        return None
    hidden = {f.get("finger") for f in (h0.get("fingers") or []) if isinstance(f, dict) and f.get("visible") is False}
    if _find_key(thumb_in, name) is False:
        hidden.add("thumb")
    geo = _geo_by_finger(_find_key(pos_in, name), h0, hidden,
                         lambda key: print(f"  ! reference/{GUIDE_POS_FILE}: {name} {key} 값이 이상해서 쓰지 않아요"))
    return {"path": p, "geo": geo, "side": side} if geo else None


def _pick_guide_photo(photos, side, want):
    g = photos.get(want) if want else None
    if want and not g:
        print(f"  ! 설정의 참조용 손({side}) {want} 를 reference 에서 찾지 못해서 hand_side.json 으로 골라요")
    return g or next((v for v in photos.values() if v["side"] == side), None)


def load_guide_hands(files=None, info_dir=GUIDE_INFO, photo_dir=GUIDE_DIR):
    """reference 의 hand_side · thumb_visible · nail_positions · hand_fingers.json 을 읽기만 해서
    -> {"left"|"right": {"path", "geo": {1~5: {"tip", "base", "w"}}}}.
    손 = hand_side.json (없으면 hand_fingers.json 의 side). 엄지 = thumb_visible.json 이 false 면 빼요.
    hand_fingers.json 에서 visible: false 인 손가락도 빼요. files {"left"/"right": 파일} 로 직접 고를 수도 있어요."""
    data = _read_guide_files(info_dir)
    side_in, _, pos_in, fing_in = data
    photos = {}
    for name in dict.fromkeys(list(side_in) + list(pos_in) + list(fing_in)):
        g = _guide_photo(name, data, photo_dir)
        if g:
            photos[os.path.basename(g["path"])] = g
    out = {}
    for side in ("left", "right"):
        g = _pick_guide_photo(photos, side, str((files or {}).get(side) or ""))
        if g:
            out[side] = {"path": g["path"], "geo": g["geo"]}
        else:
            print(f"  ! reference/{GUIDE_SIDE_FILE} 에 {'왼손' if side == 'left' else '오른손'} 사진이 없어요")
    return out


FINGER_KO = ("엄지", "검지", "중지", "약지", "새끼")


class _RefReader:
    """레퍼런스 손 정보 JSON 을 읽으면서 키 이름을 장면 사진 id 로 맞춰요 (모르는 키는 모아 뒀다가 알려 줘요)."""

    def __init__(self, info_dir, ids):
        self.info_dir, self.idset = info_dir, set(ids)
        self.by_stem = {os.path.splitext(i)[0]: i for i in ids}
        self.unknown = set()

    def norm(self, k):          # 키 이름 맞추기: 역슬래시 -> /, 확장자가 빠졌거나 달라도 같은 사진으로
        k = str(k).replace("\\", "/").strip()
        hit = k if k in self.idset else self.by_stem.get(k) or self.by_stem.get(os.path.splitext(k)[0])
        if not hit:
            self.unknown.add(k)
        return hit

    def read(self, name):
        raw = _read_json_loose(os.path.join(self.info_dir, name))
        if not isinstance(raw, dict):
            print(f"  ! {name}: {{ \"사진\": 값 }} 모양이 아니라서 쓰지 않아요")
            return {}
        return {n: v for n, v in ((self.norm(k), v) for k, v in raw.items() if not str(k).startswith("_")) if n}


def _hand_nails(h):
    """hand_fingers.json 의 손 하나 -> {손가락 번호: (x, y)} (보이는 손톱만)."""
    nails = {}
    for f in h.get("fingers") or []:
        if not (f.get("visible") and f.get("finger") in FINGER_KEYS):
            continue
        try:
            x, y = float(f["x"]), float(f["y"])
        except (KeyError, TypeError, ValueError):
            continue
        nails[FINGER_KEYS.index(f["finger"]) + 1] = (max(0.0, min(1.0, x)), max(0.0, min(1.0, y)))
    return nails


def _photo_hands(k, e, side_in, thumb_in, pos_in):
    """사진 1장의 손들 [{"side", "nails", "geo"}]. 손가락 = hand_fingers.json.
    주된 손(첫 손): 손 = hand_side.json, 엄지 = thumb_visible.json, 손톱 끝 · 뿌리 방향 = nail_positions.json."""
    hands = []
    for i, h in enumerate((e.get("hands") or []) if isinstance(e, dict) else []):
        nails, geo, side = _hand_nails(h), {}, h.get("side")
        if i == 0:
            side = side_in.get(k, side)
            if thumb_in.get(k) is False:
                nails.pop(1, None)
            geo = {n: g for n, g in pos_in.get(k, {}).items() if n in nails}
            miss = [FINGER_KO[n - 1] for n in sorted(nails) if n not in geo]
            if miss:
                print(f"  ! {k}: {REF_POS_FILE} 에 {' '.join(miss)} 손톱 끝 · 뿌리가 없어요 (그 손가락은 위치만 알려줘요)")
        if side in ("left", "right") and nails:
            hands.append({"side": side, "nails": nails, "geo": {n: g for n, g in geo.items() if n in nails}})
    return hands


def _print_ref_summary(ids, fingers, sides, side_in, thumb_in, unknown):
    print(f"레퍼런스 손 정보(읽기 전용): {REF_FINGERS_FILE} {len(fingers)}장 · {REF_SIDE_FILE} {len(side_in)}장 · "
          f"{REF_THUMB_FILE} {len(thumb_in)}장 / 장면 사진 {len(ids)}장")
    for k in ids:
        hs = fingers.get(k)
        if hs:
            print(f"  {k}: " + " / ".join(f"{'왼손' if h['side'] == 'left' else '오른손'} "
                                         + " ".join(FINGER_KO[n - 1] for n in sorted(h["nails"])) for h in hs)
                  + (" · 팁 직접 붙이기 OK" if all(set(h["nails"]) <= set(h["geo"]) for h in hs[:1]) else
                     f" · ({REF_POS_FILE} 에 손톱 끝 · 뿌리가 없는 손가락이 있어서 팁은 이미지 모델이 그려요)"))
        else:
            print(f"  ! {k}: {REF_FINGERS_FILE} 에 손톱 위치가 없어요 -> "
                  + (f"{'왼손' if sides.get(k) == 'left' else '오른손'}으로만 알려 주고 손가락은 이미지 모델이 찾아요"
                     if k in sides else "손·손가락 모두 이미지 모델이 찾아요"))
    for k in sorted(unknown):
        print(f"  ! 파일에 있는데 nailhand 에 없는 사진이라 무시해요: {k}")


def load_ref_hands(info_dir, scenes):
    """레퍼런스 손 정보 파일들을 읽어서 합쳐요 (읽기 전용, 인식 모델 호출 없음).
    돌려주는 값: (sides {사진 id: "left"|"right"}, fingers {사진 id: [{"side", "nails": {1~5: (x, y)}}]})
    nails 번호: 1=엄지, 2=검지, 3=중지, 4=약지, 5=새끼 - 팁 세트도 1번=엄지 ... 5번=새끼라서 같은 번호끼리 짝지어요."""
    ids = [s["id"] for s in scenes]
    rd = _RefReader(info_dir, ids)
    side_in = {k: v for k, v in rd.read(REF_SIDE_FILE).items() if v in ("left", "right")}
    thumb_in = {k: v for k, v in rd.read(REF_THUMB_FILE).items() if isinstance(v, bool)}
    pos_raw, fing_raw = rd.read(REF_POS_FILE), rd.read(REF_FINGERS_FILE)
    pos_in = {}                                   # 사진 -> {손가락 번호: {"tip", "base", "w"[, "box"]}} (보이는 손톱만)
    for k in dict.fromkeys(list(pos_raw) + list(fing_raw)):
        pos_in[k] = _geo_by_finger(pos_raw.get(k), _first_hand(fing_raw.get(k)), on_bad=lambda name, k=k: print(
            f"  ! {REF_POS_FILE}: {k} {name} 값이 이상해서 쓰지 않아요"))
    fingers = {}
    for k, e in fing_raw.items():
        hands = _photo_hands(k, e, side_in, thumb_in, pos_in)
        if hands:
            fingers[k] = hands
    sides = dict(side_in)
    for k, hs in fingers.items():
        sides.setdefault(k, hs[0]["side"])
    _print_ref_summary(ids, fingers, sides, side_in, thumb_in, rd.unknown)
    return sides, fingers


def scene_contact_sheet(scenes):
    """장면 사진을 분위기(폴더)별 한 열씩, 번호를 붙여 한 장으로. (PIL 이미지 또는 None)"""
    from PIL import Image, ImageDraw, ImageFont, ImageOps
    if not scenes:
        return None
    cats = list(dict.fromkeys(s["category"] for s in scenes))
    cols = {c: [i for i, s in enumerate(scenes) if s["category"] == c] for c in cats}
    rows = max(len(v) for v in cols.values())
    cw, ch = 220, 280
    sheet = Image.new("RGB", (cw * len(cats), ch * rows), (255, 255, 255))
    try:
        font = ImageFont.load_default(size=36)
    except Exception:
        font = ImageFont.load_default()
    d = ImageDraw.Draw(sheet)
    for c_i, c in enumerate(cats):
        for r_i, idx in enumerate(cols[c]):
            im = ImageOps.exif_transpose(Image.open(scene_path(scenes[idx]["id"]))).convert("RGB")
            im = ImageOps.fit(im, (cw - 8, ch - 8), Image.LANCZOS)
            x, y = c_i * cw, r_i * ch
            sheet.paste(im, (x + 4, y + 4))
            d.ellipse((x + 10, y + 10, x + 62, y + 62), fill=(255, 255, 255), outline=(0, 0, 0), width=3)
            d.text((x + 36, y + 36), str(idx + 1), fill=(0, 0, 0), font=font, anchor="mm")
    return sheet
