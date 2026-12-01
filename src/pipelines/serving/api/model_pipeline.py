"""모델 코드를 불러 생성·수정·문구 작성을 하나씩 처리한다.

모델 폴더는 고치지 않는다. 모델이 돌려주는 값을 서빙 API 형식(PNG, 문자열, ApiError)으로 바꾸기만 한다.
"""

import base64
import io
import queue
import threading
import time
from types import SimpleNamespace

from PIL import Image

from src.pipelines.serving.api import model_path  # noqa: F401  아래 모델 코드를 불러오려면 먼저 실행돼야 한다.
from src.pipelines.serving.common.generation import IMAGES, failed_error, timeout_error
from src.pipelines.serving.common.price_table import mark_price_table
from src.pipelines.serving.common.validation import ApiError

import api_schema
from nailshot import instagram, result_edit
from nailshot.banner import BannerJob
from nailshot.config import UserError
from nailshot.price_text import PRICE_RE, repeat_price_for_all
from nailshot.uploads import read_design

QUALITY = "normal"
# 가격표는 /copy로 다시 들어온다. 이 크기면 압축이 전혀 안 되는 사진도 장당 10MB 한도를 넘지 않는다.
PRICE_TABLE_MAX_SIDE = 1800
# 입력을 바꾸면 해결되는 모델 오류. 그 밖의 모델 오류는 GENERATION_FAILED로 보낸다.
PHOTO_ERRORS = ("INVALID_IMAGE", "NO_NAILS_DETECTED")
PROMPT_ERRORS = ("INVALID_REQUEST", "CONTENT_POLICY")


def api_error(kind: str, code: str, message: str, photo_field: str, prompt_field: str) -> ApiError:
    """모델 오류 코드를 서빙 API 오류로 바꾼다."""
    if code in PHOTO_ERRORS:
        return ApiError(code, message, field=photo_field)
    if code in PROMPT_ERRORS:
        return ApiError(code, message, field=prompt_field)
    if code == "UPSTREAM_TIMEOUT":
        return timeout_error(kind)
    print(f"모델 오류 [{code}]: {message}")
    return failed_error(kind)


def open_photo(model, photo: bytes) -> tuple[bytes, Image.Image]:
    """모델의 사진 읽기 함수는 업로드 객체를 받으므로, 같은 모양(.file)으로 감싸서 넘긴다."""
    return read_design(SimpleNamespace(file=io.BytesIO(photo)), model.a.ref_size)


def png_bytes(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def png_result(image: Image.Image) -> tuple[bytes, str]:
    return png_bytes(image), "image/png"


def data_url_bytes(url: str) -> bytes:
    return base64.b64decode(url.split(",", 1)[1])


def price_table_png(content: bytes) -> bytes:
    image = Image.open(io.BytesIO(content)).convert("RGB")
    image.thumbnail((PRICE_TABLE_MAX_SIDE, PRICE_TABLE_MAX_SIDE))
    return mark_price_table(png_bytes(image))


# ---------------------------------------------------------------- /generate
def banner_request(model, photo: bytes, prompt: str, shop: str) -> dict:
    """BannerJob이 받는 요청. 가격표가 첫 결과여야 하므로 가격이 없으면 이미지를 만들기 전에 거절한다."""
    item = open_photo(model, photo)
    prices, desc, rules, expected_sets = model.read_prices(prompt)
    if not prices and not rules:
        # 모델은 가격 읽기에 실패해도 '가격 없음'으로 돌려준다. 가격이 적혀 있으면 사용자 탓으로 돌리지 않는다.
        if PRICE_RE.search(prompt):
            raise failed_error(IMAGES)
        raise ApiError("PRICE_REQUIRED", "네일팁 세트의 가격을 함께 입력해 주세요.", field="prompt")
    return {
        "items": [item],
        "desc": desc,
        "prices": prices,
        "price_rules": rules,
        "expected_sets": expected_sets,
        "brand": shop.strip(),
        "repeat_price_for_all": repeat_price_for_all(prices, rules, prompt),
        "level": api_schema.QUALITY_TO_LEVEL[QUALITY],
        "effort": "",
        "length": "auto",
        "shape": "auto",
        "split": True,
        "user_dir": "",
    }


def start_job(job: BannerJob) -> None:
    """뒤에서 돌린다. 모델이 예외로 끝나도 끝 표시(None)를 넣어, 서버 상한까지 기다리지 않게 한다."""

    def run() -> None:
        try:
            job.run_all()
        except Exception as error:
            print(f"생성 작업 오류: {error!r}")
        finally:
            job.q.put(None)

    threading.Thread(target=run, daemon=True).start()


def job_events(job: BannerJob, deadline: float):
    while True:
        try:
            event = job.q.get(timeout=max(0.0, deadline - time.monotonic()))
        except queue.Empty:
            raise timeout_error(IMAGES) from None
        if event is None:
            return
        yield event


def collect_ads(job: BannerJob, deadline: float) -> tuple[bytes | None, dict[int, bytes], list[dict]]:
    """이벤트를 모아 (가격표, {세트 번호: 네일팁}, 실패한 세트)로 정리한다."""
    price_table, nail_tips, errors = None, {}, []
    for kind, event in job_events(job, deadline):
        if kind == "price_sheet":
            price_table = data_url_bytes(event["image"])
        elif kind == "sets" and price_table is None:
            # 가격표는 세트 목록보다 먼저 온다. 없으면 웹이 결과를 쓸 수 없으니 이미지 비용을 쓰기 전에 멈춘다.
            return None, {}, []
        elif kind == "item_banner":
            nail_tips[event["item"]] = data_url_bytes(event["image"])
        elif kind == "item_error":
            errors.append(event)
    return price_table, nail_tips, errors


def generate_ads(model, photo: bytes, prompt: str, shop: str, deadline: float) -> list[dict]:
    """가격표 1장을 맨 앞에 두고, 세트 순서대로 네일팁 이미지를 붙인다. 실패한 세트는 뺀다."""
    request = banner_request(model, photo, prompt, shop)
    job = BannerJob(model, request, png_result, design_out=lambda analysis: None, show_cost=False)
    start_job(job)
    try:
        price_table, nail_tips, errors = collect_ads(job, deadline)
    finally:
        job.cancel_event.set()
    if not nail_tips and errors:
        raise api_error(IMAGES, errors[0]["code"], errors[0]["message"], "images", "prompt")
    if price_table is None or not nail_tips:
        raise failed_error(IMAGES)
    return [
        {"type": "price_table", "png": price_table_png(price_table)},
        *({"type": "nail_tip", "png": nail_tips[item]} for item in sorted(nail_tips)),
    ]


# ---------------------------------------------------------------- /edit
def edit_prompt(common: str, individual: str) -> str:
    if common and individual:
        return f"공통 요청: {common}\n이 이미지 요청(공통 요청과 충돌하면 우선): {individual}"
    return common or individual


def edit_ad(model, image: bytes, common: str, individual: str) -> list[dict]:
    _, current = open_photo(model, image)
    edited = result_edit.edit_image(model, current, edit_prompt(common, individual))
    return [{"png": png_bytes(edited)}]


# ---------------------------------------------------------------- /copy
def write_copy(model, images: list[bytes], store: dict[str, str]) -> dict:
    photos = [open_photo(model, image)[1] for image in images]
    profile = instagram.shop_profile(
        store.get("shop", ""),
        store.get("instagramId", ""),
        store.get("businessHours", ""),
        store.get("booking", ""),
    )
    post = instagram.write_post(model, photos, profile)
    return {"caption": post["caption"], "hashtags": " ".join(post["hashtags"])}
