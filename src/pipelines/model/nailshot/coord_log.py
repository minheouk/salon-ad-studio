"""세트 나누기 좌표를 실험 기록에 남겨요 (API 호출 없음 - 나중에 luna 가 어디를 틀렸는지 다시 그려 보려고).

기록 칸 2개 (실험 보고서 '세트별 결과' + runs.jsonl):
  - LUNA_KEY: luna 가 답한 팁 좌표. 세트를 찾은 사진(회전 보정했으면 돌린 사진) 기준 0~1 비율.
    팁마다 [가운데 x, y, 손톱 끝 x, y, 뿌리 x, y, 폭] (모르는 값은 null)
  - ROW_KEY: 잘라낸 세트 사진(픽셀) 위의 팁 좌표. luna 값과 사진에서 재서 보정한 값을 나란히.
    팁마다 [가운데 x, y, 손톱 끝 x, y, 뿌리 x, y]. 보정이 없으면 '보정' = '같음'."""
import json

LUNA_KEY = "luna 팁 좌표(세트 찾은 사진 비율)"
ROW_KEY = "세트 사진 팁 좌표(luna -> 보정, px)"


def _r(v, nd):
    return None if v is None else round(float(v), nd)


def luna_coords(st, turn=0.0):
    """luna 세트 1개 -> 기록용 JSON 글자 (팁 순서는 luna 가 답한 그대로)."""
    tips = [[_r(t.get(k), 3) for k in ("x", "y", "ex", "ey", "bx", "by", "w")] for t in st.get("tips", [])]
    out = {"회전 보정(도)": round(float(turn or 0), 1), "팁 길이": _r(st.get("tip_length"), 3), "팁": tips}
    return json.dumps(out, ensure_ascii=False)


def _pts(h):
    def xy(p):
        return [None, None] if not p else [_r(p[0], 1), _r(p[1], 1)]
    n = len(h.get("pts") or [])
    ends, bases = h.get("ends") or [None] * n, h.get("bases") or [None] * n
    return [xy(p) + xy(e) + xy(b) for p, e, b in zip(h.get("pts") or [], ends, bases)]


def row_coords(img, before, after):
    """세트 사진 위 팁 좌표: luna(before hints) -> 보정(after hints) 기록용 JSON 글자."""
    a, b = _pts(before), _pts(after)
    out = {"세트 사진 크기": list(img.size), "luna": a, "보정": "같음" if a == b else b}
    return json.dumps(out, ensure_ascii=False)
