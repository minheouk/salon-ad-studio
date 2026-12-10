"""결과 수정 2가지
  - 다른 장면 추천 (POST /api/recommend_scene): 같은 분위기 폴더의 아직 안 쓴 장면 사진에 같은 팁 세트를 다시 입혀요
  - 프롬프트 수정 (POST /api/edit): 지금 결과 사진을 사용자가 적은 대로만 고쳐요
    여러 장을 한 번에 고칠 때는 edit_images 가 사진마다 따로, 동시에 고쳐요
"""
import base64
import io
import json
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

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


# ---------------------------------------------------------------------------------------------- 여러 장 프롬프트 수정
def edit_images(items, edit_one, workers, deadline, on_done, cancel):
    """여러 장을 사진마다 따로, 동시에 고쳐요 -> {사진 ID: 고친 사진 또는 UserError} (items 순서 그대로)

    items: [(사진 ID, 사진, 프롬프트)] - 사용자가 고른 사진만. 호출 한 번에는 그 사진 1장만 들어가서 다른 사진은 바뀌지 않아요
    edit_one(사진, 프롬프트) -> 고친 사진. 네일팁은 edit_image, 가격표는 서빙의 '판단 -> 수정' 함수를 그대로 넘겨요
    workers: 동시에 고칠 사진 수. 실제로 OpenAI 에 동시에 나가는 수는 model.slots(서빙의 수정 자리)가 한 번 더 막아서
             생성 자리를 빼앗지 않아요
    deadline: time.monotonic() 기준 마감. 지나면 새 사진은 시작하지 않아요 (비용만 쓰고 버려지는 호출을 막으려고)
    on_done(사진 ID, 결과): 한 장 끝날 때마다 바로 불러요. 나중에 시간 초과가 나도 끝난 사진은 살릴 수 있게
    cancel: threading.Event. 사용자가 중지를 누르면 서빙이 켜요. 켜진 뒤에는 새 사진을 시작하지 않아요.
            이미 OpenAI 로 보낸 사진은 끊을 수 없어서 끝까지 기다리고, 그 결과는 그대로 돌려줘요 (비용을 이미 냈으니까)
    """
    rate_limited = threading.Event()        # 429 를 받으면 남은 사진은 시작하지 않아요 (웹의 기존 동작과 같게)

    def run(item):
        key, image, prompt = item
        result = _skip_reason(deadline, rate_limited, cancel) or _edit_or_error(edit_one, image, prompt, rate_limited)
        on_done(key, result)
        return key, result

    with ThreadPoolExecutor(max_workers=workers) as ex:
        return dict(ex.map(run, items))


def _skip_reason(deadline, rate_limited, cancel):
    """이 사진을 시작하지 않을 이유 (UserError). 시작해도 되면 None"""
    if cancel.is_set():
        # 사용자가 멈춘 것이라 HTTP 표준 코드가 없어요. 499 = 요청한 쪽이 그만둔 경우에 흔히 쓰는 값
        return UserError(499, "수정을 중지해서 이 사진은 수정하지 않았어요.", "CANCELLED")
    if rate_limited.is_set():
        return UserError(429, "OpenAI 사용량 한도에 걸려 이 사진은 수정하지 않았어요. 잠시 후 다시 시도해 주세요.")
    if time.monotonic() >= deadline:
        return UserError(504, "수정 시간이 다 돼서 이 사진은 시작하지 않았어요. 다시 시도해 주세요.")
    return None


def _edit_or_error(edit_one, image, prompt, rate_limited):
    """한 장 고치기. 실패해도 예외를 올리지 않고 UserError 로 돌려줘서 다른 사진은 계속 돼요"""
    try:
        return edit_one(image, prompt)
    except UserError as e:
        if e.code == "RATE_LIMITED":
            rate_limited.set()
        return e
    except Exception as e:
        print(f"  ! 사진 수정 실패: {type(e).__name__}: {e}")
        return UserError(500, "이 사진을 수정하지 못했어요. 다시 시도해 주세요.")
