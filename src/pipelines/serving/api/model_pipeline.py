"""모델 코드를 불러 생성·수정·문구 작성을 하나씩 처리한다.

모델 폴더는 고치지 않는다. 모델이 돌려주는 값을 서빙 API 형식(PNG, 문자열, ApiError)으로 바꾸기만 한다.
"""

import base64
import copy
import queue
import threading
import time
from functools import partial

from PIL import Image

from src.pipelines.serving.api import model_path  # noqa: F401  아래 모델 코드를 불러오려면 먼저 실행돼야 한다.
from src.pipelines.serving.api.images import open_photo, png_bytes
from src.pipelines.serving.api.price_table_image import PriceTableJob, edit_price_table
from src.pipelines.serving.common.generation import (
    CANCEL_CHECK_SECONDS,
    EDIT,
    IMAGES,
    failed_error,
    stop_if_cancelled,
    timeout_error,
)
from src.pipelines.serving.common.price_table import read_price_table
from src.pipelines.serving.common.validation import ApiError

import api_schema
from nailshot import instagram, result_edit
from nailshot.config import UserError
from nailshot.price_text import PRICE_RE, repeat_price_for_all

QUALITY = "normal"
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


def png_result(image: Image.Image) -> tuple[bytes, str]:
    return png_bytes(image), "image/png"


def data_url_bytes(url: str) -> bytes:
    return base64.b64decode(url.split(",", 1)[1])


# ---------------------------------------------------------------- /generate
def banner_request(model, photo: bytes, prompt: str, shop: str) -> dict:
    """생성 작업(BannerJob)이 받는 요청. 가격표가 첫 결과여야 하므로 가격이 없으면 이미지를 만들기 전에 거절한다."""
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


class StopAwareSlots:
    """모델의 이미지 호출 자리(model.slots)를 감싼다.

    모델은 세트를 모두 한꺼번에 시작하고, 각 세트가 자리를 얻으면 중지 여부를 보지 않고 OpenAI를 부른다.
    그래서 자리를 기다리는 동안 작업이 멈췄으면(중지 요청·시간 초과) 호출하지 않고 InterruptedError를 낸다.
    모델의 BannerJob은 이 예외를 '취소'로 처리한다. 이미 자리를 얻어 보낸 호출은 끝까지 간다.
    """

    def __init__(self, slots, stopped: threading.Event) -> None:
        self.slots = slots
        self.stopped = stopped

    def __enter__(self):
        while not self.stopped.is_set():
            if self.slots.acquire(timeout=CANCEL_CHECK_SECONDS):
                if not self.stopped.is_set():
                    return self
                self.slots.release()
                break
        raise InterruptedError("generation cancelled")

    def __exit__(self, *exc) -> bool:
        self.slots.release()
        return False


def stop_aware_model(model, stopped: threading.Event):
    """작업 하나만 쓰는 얕은 복사본. 비용 기록과 자리 수는 원래 모델과 함께 쓴다."""
    job_model = copy.copy(model)
    job_model.slots = StopAwareSlots(model.slots, stopped)
    return job_model


def start_job(job: PriceTableJob) -> None:
    """뒤에서 돌린다. 모델이 예외로 끝나도 끝 표시(None)를 넣어, 서버 상한까지 기다리지 않게 한다."""

    def run() -> None:
        try:
            job.run_all()
        except Exception as error:
            print(f"생성 작업 오류: {error!r}")
        finally:
            job.q.put(None)

    threading.Thread(target=run, daemon=True).start()


def job_events(job: PriceTableJob, deadline: float, cancelled: threading.Event):
    """중지 요청(AI-04)이 오면 기다리지 않고 멈춘다. 돌고 있는 호출은 끝나고, 다음 단계는 시작하지 않는다."""
    while True:
        stop_if_cancelled(cancelled, IMAGES)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise timeout_error(IMAGES)
        try:
            event = job.q.get(timeout=min(remaining, CANCEL_CHECK_SECONDS))
        except queue.Empty:
            continue
        if event is None:
            return
        yield event


def collect_ads(
    job: PriceTableJob, deadline: float, cancelled: threading.Event
) -> tuple[dict[int, bytes], list[dict]]:
    """이벤트를 모아 ({세트 번호: 네일팁}, 실패한 세트)로 정리한다."""
    nail_tips, errors = {}, []
    for kind, event in job_events(job, deadline, cancelled):
        if kind == "sets" and job.price_table is None:
            # 가격표는 세트 목록보다 먼저 만들어진다. 없으면 웹이 결과를 쓸 수 없으니 이미지 비용을 쓰기 전에 멈춘다.
            return {}, []
        if kind == "item_banner":
            nail_tips[event["item"]] = data_url_bytes(event["image"])
        elif kind == "item_error":
            errors.append(event)
    return nail_tips, errors


def generate_ads(
    model, photo: bytes, prompt: str, shop: str, deadline: float, cancelled: threading.Event
) -> list[dict]:
    """가격표 1장을 맨 앞에 두고, 세트 순서대로 네일팁 이미지를 붙인다. 실패한 세트는 뺀다."""
    request = banner_request(model, photo, prompt, shop)
    # 가격 읽기(글 호출) 뒤 중지 요청이 와 있으면 이미지 작업을 시작하지 않는다.
    stop_if_cancelled(cancelled, IMAGES)
    job = PriceTableJob(model, request, png_result, design_out=lambda analysis: None, show_cost=False)
    job.model = stop_aware_model(model, job.cancel_event)
    start_job(job)
    try:
        nail_tips, errors = collect_ads(job, deadline, cancelled)
    finally:
        # 모델 작업은 이 표시를 보고, 돌고 있는 호출이 끝나면 다음 세트를 시작하지 않는다.
        job.cancel_event.set()
    if not nail_tips and errors:
        raise api_error(IMAGES, errors[0]["code"], errors[0]["message"], "images", "prompt")
    if job.price_table is None or not nail_tips:
        raise failed_error(IMAGES)
    return [
        {"type": "price_table", "png": job.price_table},
        *({"type": "nail_tip", "png": nail_tips[item]} for item in sorted(nail_tips)),
    ]


# ---------------------------------------------------------------- /edit
def edit_prompt(common: str, individual: str) -> str:
    if common and individual:
        return f"공통 요청: {common}\n이 이미지 요청(공통 요청과 충돌하면 우선): {individual}"
    return common or individual


def edit_ad(
    model, judge, image: bytes, common: str, individual: str, cancelled: threading.Event
) -> list[dict]:
    prompt = edit_prompt(common, individual)
    price_table = read_price_table(image)
    if price_table:
        stop = partial(stop_if_cancelled, cancelled, EDIT)
        return [{"png": edit_price_table(model, judge, price_table, prompt, individual, stop)}]
    _, current = open_photo(model, image)
    return [{"png": png_bytes(result_edit.edit_image(model, current, prompt))}]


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
