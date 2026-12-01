"""결과 수정 2가지
  - 다른 장면 추천 (POST /api/recommend_scene): 같은 분위기 폴더의 아직 안 쓴 장면 사진에 같은 팁 세트를 다시 입혀요
  - 프롬프트 수정 (POST /api/edit): 지금 결과 사진을 사용자가 적은 대로만 고쳐요
"""
import base64
import io
import json
import urllib.parse

from PIL import Image, ImageOps

import api_schema as S
from nailshot.config import UserError
from nailshot.price_text import strip_prices
from nailshot.scenes import list_scenes, scene_path

MAX_TIPS = 5
EDIT_PROMPT_EN = ("Edit the provided current nail-art result according to the user's request. "
                  "Preserve all visual elements unless the user explicitly asks to change them. "
                  "Make only the requested changes. User request: ")


# ---------------------------------------------------------------------------------------------- 다른 장면 추천
def parse_used(text):
    """화면이 보낸 이미 쓴 장면 id 목록(JSON 배열). 틀린 형식이면 빈 목록."""
    try:
        used = set(json.loads(text or "[]"))
    except (TypeError, ValueError):
        return set()
    return used if all(isinstance(x, str) for x in used) else set()


def _folder(scene_id):
    return scene_id.split("/", 1)[0]


def _next_unused(scenes, current, current_id, used):
    """template_id 없이 부른 예전 화면용: 같은 분위기 폴더의 다음 안 쓴 장면 (없으면 다른 폴더)"""
    same = [s for s in scenes if current and _folder(s["id"]) == _folder(current["id"])]
    left = [s for s in same + scenes if s["id"] not in used and s["id"] != current_id]
    if not left:
        raise UserError(400, "사용할 수 있는 다른 장면 템플릿이 더 없어요.", "NOT_FOUND")
    return left[0]


def _check_template(template, current, current_id, used):
    if not template:
        raise UserError(404, "요청한 장면 템플릿을 찾을 수 없어요.", "NOT_FOUND")
    if current and _folder(template["id"]) != _folder(current["id"]):
        raise UserError(400, "현재 장면과 같은 폴더의 템플릿만 추천할 수 있어요.", "INVALID_REQUEST")
    if template["id"] in used or template["id"] == current_id:
        raise UserError(400, "이미 사용한 템플릿이에요.", "INVALID_REQUEST")


def pick_template(current_id, template_id, used):
    """다음에 쓸 장면 (list_scenes 항목)"""
    scenes = list_scenes()
    if not scenes:
        raise UserError(400, "nailhand 폴더에 장면 템플릿 이미지가 없어요.", "NOT_FOUND")
    current = next((s for s in scenes if s["id"] == current_id), None)
    if not template_id:
        return _next_unused(scenes, current, current_id, used)
    template = next((s for s in scenes if s["id"] == template_id), None)
    _check_template(template, current, current_id, used)
    return template


def open_scene(template):
    path = scene_path(template["id"])
    if not path:
        raise UserError(404, "선택한 장면 템플릿을 찾을 수 없어요.", "NOT_FOUND")
    try:
        with Image.open(path) as opened:
            return ImageOps.exif_transpose(opened).convert("RGB")
    except Exception as e:
        raise UserError(400, f"장면 템플릿 이미지를 읽지 못했어요: {type(e).__name__}", "INVALID_IMAGE")


def recommend_scene(model, raw, design, tips, form):
    """같은 팁 세트(tips = 처음 생성 때 잘라 둔 팁 사진)를 다른 장면 사진에 -> (결과 사진, 응답 헤더)
    form: current_scene_id, template_id, used_scene_ids, desc, quality, analysis_effort, nail_length, nail_shape"""
    template = pick_template(form["current_scene_id"], form["template_id"], parse_used(form["used_scene_ids"]))
    scene_image = open_scene(template)
    if not tips:
        raise UserError(422, "개별 네일 팁 이미지를 찾지 못해 모양을 그대로 유지할 수 없어요. "
                        "팁 모음 사진으로 세트를 다시 나눠 주세요.", "INVALID_REQUEST")
    ref, analysis = model.analyze_design(raw, design, effort=form["analysis_effort"] or None, tipset=True,
                                         tip_images=tips)
    out, ms, info = model.generate_scene(
        scene_image, ref, desc=strip_prices(form["desc"]), size=S.QUALITY_TO_LEVEL[form["quality"]],
        scene_id=template["id"], analysis=analysis, nail_length=form["nail_length"],
        nail_shape=form["nail_shape"], tip_images=tips)
    headers = {"X-Scene-Id": urllib.parse.quote(template["id"], safe=""),
               "X-Scene-Label": urllib.parse.quote(template["label"], safe=""),
               "X-Generation-Ms": str(int(ms)), "X-Generation-Usd": str(info.get("usd") or 0)}
    return out, headers


# ---------------------------------------------------------------------------------------------- 프롬프트 수정
def edit_image(model, current, prompt, fake=False):
    """지금 결과 사진 + 수정 요청 -> 고친 사진. --fake 면 그대로 돌려줘요."""
    if not prompt.strip():
        raise UserError(422, "수정할 내용을 입력해 주세요.", "INVALID_REQUEST")
    if fake:
        return current
    buf = io.BytesIO()
    current.save(buf, format="PNG")
    kw = {"model": model.model, "prompt": EDIT_PROMPT_EN + prompt.strip(),
          "image": [("current.png", buf.getvalue(), "image/png")], "size": "auto", "quality": "medium"}
    model._image_options(kw, False)
    b64, usage, ms = model._image_call(kw)
    out = Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB")
    try:
        model.cost.record(usage, model.model, kw["quality"], kw.get("complexity"),
                          f"{out.width}x{out.height}", ms / 1000, "(프롬프트 수정)")
    except Exception as e:
        print(f"  ! 수정 비용 기록 실패 (그림은 정상): {type(e).__name__}: {e}")
    return out
