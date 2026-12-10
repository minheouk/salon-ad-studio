"""실제 서빙 API 테스트. 모델의 BannerJob·edit_image·write_post는 그대로 쓰고 OpenAI 호출만 가짜로 바꾼다."""

import base64
import io
import json
import os
import threading
import time
from http.server import ThreadingHTTPServer
from types import SimpleNamespace

import pytest
from PIL import Image

from src.pipelines.serving.api import price_table_image
from src.pipelines.serving.api.generation import ModelGenerator
from src.pipelines.serving.api.model_loader import apply_quality, keep_langfuse_off, model_options
from src.pipelines.serving.common import generation as common_generation
from src.pipelines.serving.common.http_api import ApiHandler
from src.pipelines.serving.common.validation import MAX_FILE_BYTES
from tests.serving.test_mock_server import STORE_FIELDS, cancel, copy, edit, generate, generate_with_id, request

from nailshot import banner  # isort: skip  (price_table_image가 모델 폴더를 불러오기 경로에 넣은 뒤에 불러온다)
from nailshot.config import QUALITY, UserError, load_settings
from nailshot.price_text import parse_prices

PROMPT = "겨울 분위기. 총 3세트, 전부 4만원"


def image_bytes(image: Image.Image, fmt: str = "PNG") -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, fmt)
    return buffer.getvalue()


PHOTO = image_bytes(Image.new("RGB", (1200, 900), (200, 180, 190)))


class FakeModel:
    """OpenAI를 부르지 않고 정해진 값을 돌려준다. 호출 내용을 기록해 테스트가 확인한다."""

    def __init__(self):
        settings, _ = load_settings()
        self.a = SimpleNamespace(settings=settings, ref_size=1024)
        self.model, self.cost, self.complexity = "gpt-image-2", None, None
        self.slots = threading.Semaphore(2)
        self.client_options = []
        self.client = SimpleNamespace(with_options=self.with_options)
        self.sheet_calls, self.scene_calls, self.edit_calls, self.copy_calls = [], [], [], []
        self.failing_scenes = 0
        self.label_checks, self.label_answer = [], {"changes_labels": False}
        self.lock = threading.Lock()
        self.scene_delay = 0

    def with_options(self, **options):
        self.client_options.append(options)
        return SimpleNamespace(options=options)

    def read_prices(self, text):
        return parse_prices(text)

    def split_sheet(self, img, effort=None, expected_sets=0):
        self.sheet_calls.append(expected_sets)
        return [
            {
                "tips": [{"x": 0.15 + 0.17 * k, "y": (n + 1) / 4} for k in range(5)],
                "tip_length": 0.18,
                "complete": True,
            }
            for n in range(3)
        ], {"usd": 0.0}

    def analyze_design(self, raw, design, effort=None, tipset=False, tip_images=None):
        return design, None

    def hand_side(self, hand_id):
        return "right"

    def generate_scene(self, scene, design, **kw):
        # 실제 모델처럼 이미지 호출 자리(slots)를 얻은 뒤에 호출한다.
        with self.slots:
            with self.lock:
                self.scene_calls.append(kw)
                number = len(self.scene_calls)
            time.sleep(self.scene_delay)
        if number <= self.failing_scenes:
            raise UserError(400, "OpenAI 안전 필터에 걸린 사진이에요.", "CONTENT_POLICY")
        return Image.new("RGB", (1024, 1280), (255, 0, 0)), 10, {"usd": 0.0}

    def _luna_json(self, name, instructions, schema, content, effort="low", max_tokens=4000, label=""):
        self.label_checks.append(content[0]["text"])
        return self.label_answer

    def _image_options(self, kw, stream):
        return kw

    def _image_call(self, kw):
        self.edit_calls.append((self, kw))
        return base64.b64encode(image_bytes(Image.new("RGB", (1024, 1280)), "WEBP")).decode(), None, 10

    def _responses(self, kw, model, effort):
        self.copy_calls.append((self, kw))
        return SimpleNamespace(
            output_text=json.dumps({"caption": "오라네일 이달의 아트", "hashtags": ["겨울네일", "#nails"]})
        )


@pytest.fixture(scope="module")
def server_url():
    server = ThreadingHTTPServer(("127.0.0.1", 0), ApiHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


@pytest.fixture
def model(tmp_path, monkeypatch):
    scene = tmp_path / "scene.png"
    Image.new("RGB", (800, 1000)).save(scene)
    scenes = [{"id": "컵/scene.png", "label": "컵", "url": "/scene", "category": "컵", "keywords": "", "title": "컵"}]
    monkeypatch.setattr(banner, "list_scenes", lambda: scenes)
    monkeypatch.setattr(banner, "scene_path", lambda scene_id: str(scene))
    # 팁 자르기는 CPU 계산이 오래 걸리고 서빙이 확인할 동작이 아니다.
    monkeypatch.setattr(banner, "tip_crops", lambda design, tipset, verify=None: [design] * 5)
    return FakeModel()


@pytest.fixture
def api(server_url, model):
    ApiHandler.generator = ModelGenerator(model)
    return server_url


def error_of(response) -> tuple:
    status, _, body = response
    return status, body["error"]["code"], body["error"]["field"]


def test_generate_returns_downloadable_pngs_with_price_table_first(api, model):
    status, _, body = generate(api, PROMPT, [PHOTO])

    assert status == 200
    assert [result["type"] for result in body["results"]] == ["price_table"] + ["nail_tip"] * 3
    for result in body["results"]:
        status, headers, png = request(api + result["url"])
        assert (status, headers["Content-Type"]) == (200, "image/png")
        assert Image.open(io.BytesIO(png)).format == "PNG"
    assert model.scene_calls[0]["desc"] == parse_prices(PROMPT)[1]


def test_nail_tips_follow_the_set_order_even_when_the_first_set_finishes_last(api, monkeypatch):
    def slow_first(job, i, raw, d, tipset):
        time.sleep(0.3 * (2 - i))
        tip = image_bytes(Image.new("RGB", (1024, 1280), (i, 0, 0)))
        url = "data:image/png;base64," + base64.b64encode(tip).decode()
        job.put("item_banner", banner.S.BannerResultEvent(
            item=i, image=url, mime="image/png", width=1024, height=1280, ms=1))

    monkeypatch.setattr(banner.BannerJob, "make_item", slow_first)
    _, _, body = generate(api, PROMPT, [PHOTO])

    tips = [Image.open(io.BytesIO(request(api + result["url"])[2])) for result in body["results"][1:]]
    assert [tip.getpixel((0, 0))[0] for tip in tips] == [0, 1, 2]


def test_prompt_without_price_is_rejected_before_any_image_work(api, model):
    assert error_of(generate(api, "따뜻한 겨울 분위기", [PHOTO])) == (400, "PRICE_REQUIRED", "prompt")
    assert model.sheet_calls == []


def test_unreadable_price_is_a_server_failure_not_a_missing_price(api, model):
    model.read_prices = lambda text: ([], text, [], 0)
    assert error_of(generate(api, PROMPT, [PHOTO])) == (502, "GENERATION_FAILED", None)


def test_generation_stops_before_paying_for_images_when_no_price_table(api, model, monkeypatch):
    monkeypatch.setattr(model, "split_sheet", lambda *a, **kw: ([], {"usd": 0.0}))
    model.analyze_design = lambda *a, **kw: (time.sleep(0.3), None)
    assert error_of(generate(api, "전부 4만원", [PHOTO])) == (502, "GENERATION_FAILED", None)
    time.sleep(0.6)
    assert model.scene_calls == []


def test_set_count_mismatch_is_an_input_error(api):
    assert error_of(generate(api, "총 5세트, 전부 4만원", [PHOTO])) == (400, "INVALID_REQUEST", "prompt")


def test_failed_sets_are_left_out_of_the_results(api, model):
    model.failing_scenes = 1
    status, _, body = generate(api, PROMPT, [PHOTO])
    assert status == 200
    assert [result["type"] for result in body["results"]] == ["price_table"] + ["nail_tip"] * 2


def test_all_sets_failing_returns_the_model_error(api, model):
    model.failing_scenes = 3
    assert error_of(generate(api, PROMPT, [PHOTO])) == (400, "CONTENT_POLICY", "prompt")


def test_generation_over_the_limit_times_out_and_cancels_the_model(api, model, monkeypatch):
    jobs = []
    real = banner.BannerJob.run_all
    monkeypatch.setattr(banner.BannerJob, "run_all", lambda job: (jobs.append(job), real(job)))
    monkeypatch.setitem(common_generation.SERVER_TIMEOUT_SECONDS, common_generation.IMAGES, 2)
    model.scene_delay = 4
    assert error_of(generate(api, PROMPT, [PHOTO])) == (504, "TIMEOUT", None)
    assert jobs[0].cancel_event.is_set()


def test_model_crash_fails_at_once_instead_of_waiting_for_the_limit(api, monkeypatch):
    def crash(job):
        raise RuntimeError("boom")

    monkeypatch.setattr(banner.BannerJob, "run_all", crash)
    started = time.monotonic()
    assert error_of(generate(api, PROMPT, [PHOTO])) == (502, "GENERATION_FAILED", None)
    assert time.monotonic() - started < 5


def test_price_table_is_small_enough_to_send_back_to_edit_and_copy():
    side = price_table_image.PRICE_TABLE_MAX_SIDE
    noise = Image.frombytes("RGB", (side, side), os.urandom(side * side * 3))
    layout = {"priced": [], "layout": [], "brand": "오라네일"}
    assert len(price_table_image.price_table_png(noise, layout, ref_size=1024)) <= MAX_FILE_BYTES


def test_edit_combines_both_prompts_and_returns_one_png(api, model):
    status, _, body = edit(api, [("commonPrompt", "전체를 밝게"), ("imagePrompt", "글리터 추가")], [PHOTO])

    assert status == 200
    assert Image.open(io.BytesIO(request(api + body["result"]["url"])[2])).format == "PNG"
    prompt = model.edit_calls[0][1]["prompt"]
    assert "전체를 밝게" in prompt and "글리터 추가" in prompt


def test_edit_has_its_own_image_slot_and_never_retries(api, model):
    edit(api, [("imagePrompt", "글리터 추가")], [PHOTO])
    used = model.edit_calls[0][0]
    assert used.slots is not model.slots
    assert used.client.options["max_retries"] == 0


@pytest.mark.parametrize(("kind", "send"), [
    (common_generation.EDIT, lambda api: edit(api, [("imagePrompt", "밝게")], [PHOTO])),
    (common_generation.COPY, lambda api: copy(api, [PHOTO])),
])
def test_call_is_not_started_when_too_little_time_is_left(api, model, monkeypatch, kind, send):
    monkeypatch.setitem(common_generation.SERVER_TIMEOUT_SECONDS, kind, 10)
    assert error_of(send(api)) == (504, "TIMEOUT", None)
    assert model.edit_calls == [] and model.copy_calls == []


def test_edit_error_points_at_the_prompt_that_was_sent(api, model):
    def reject(kw):
        raise UserError(400, "OpenAI 안전 필터에 걸린 사진이에요.", "CONTENT_POLICY")

    model._image_call = reject
    ApiHandler.generator = ModelGenerator(model)
    assert error_of(edit(api, [("commonPrompt", "밝게")], [PHOTO])) == (400, "CONTENT_POLICY", "commonPrompt")


def test_copy_returns_hashtags_as_one_string(api, model):
    status, _, body = copy(api, [PHOTO, PHOTO])

    assert status == 200
    assert (body["caption"], body["hashtags"]) == ("오라네일 이달의 아트", "#겨울네일 #nails")
    sent = json.dumps(model.copy_calls[0][1]["input"], ensure_ascii=False)
    assert all(value in sent for value in STORE_FIELDS.values())


def test_copy_failure_uses_the_contract_error(api, model):
    def fail(kw, name, effort):
        raise RuntimeError("boom")

    model._responses = fail
    ApiHandler.generator = ModelGenerator(model)
    assert error_of(copy(api, [PHOTO])) == (502, "GENERATION_FAILED", None)


def test_photo_the_model_cannot_open_is_an_image_error(api):
    broken = b"\xff\xd8\xff\xc0\x00\x0b\x08\x03\x00\x04\x00\x01\x01\x11\x00\xff\xd9"
    assert error_of(generate(api, PROMPT, [broken])) == (400, "INVALID_IMAGE", "images")
    assert error_of(edit(api, [("imagePrompt", "밝게")], [broken])) == (400, "INVALID_IMAGE", "image")


def test_model_never_saves_customer_photos_to_disk():
    assert model_options().settings["debug"]["save_images"] is False


def test_quality_follows_the_settings_file(monkeypatch):
    monkeypatch.setitem(QUALITY, 768, "unset")
    apply_quality({"fast": "low", "normal": "high", "high": "max"})
    assert QUALITY[768] == "high"
    apply_quality(model_options().settings["quality"])


def test_serving_turns_langfuse_off_even_with_keys_in_env(monkeypatch):
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-lf-test")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-lf-test")
    monkeypatch.delenv("LANGFUSE_TRACING_ENABLED", raising=False)
    keep_langfuse_off()
    assert os.environ["LANGFUSE_TRACING_ENABLED"] == "false"


def test_model_team_docker_keeps_langfuse_on(monkeypatch):
    monkeypatch.setenv("LANGFUSE_TRACING_ENABLED", "true")
    keep_langfuse_off()
    assert os.environ["LANGFUSE_TRACING_ENABLED"] == "true"


def make_price_table(api) -> bytes:
    _, _, body = generate(api, PROMPT, [PHOTO])
    return request(api + body["results"][0]["url"])[2]


def edited_image(api, response) -> Image.Image:
    status, _, body = response
    assert status == 200, body
    return Image.open(io.BytesIO(request(api + body["result"]["url"])[2])).convert("RGB")


BADGE_COLOR = (48, 37, 49)


def has_badges(image: Image.Image) -> bool:
    return BADGE_COLOR in {color for _, color in image.getcolors(2**24)}


def test_background_edit_of_the_price_table_draws_the_same_labels_again(api, model):
    price_table = make_price_table(api)
    edited = edited_image(api, edit(api, [("imagePrompt", "배경만 밝게")], [price_table]))

    assert model.label_checks == ["배경만 밝게"]
    # 이미지 모델에는 글자가 없는 사진만 보낸다.
    sent = Image.open(io.BytesIO(model.edit_calls[0][1]["image"][0][1])).convert("RGB")
    assert has_badges(Image.open(io.BytesIO(price_table)).convert("RGB"))
    assert not has_badges(sent)
    # 이미지 모델의 결과(검은 사진) 위에 가격 배지가 다시 그려진다.
    assert edited.getpixel((0, 0)) == (0, 0, 0)
    assert has_badges(edited)


def test_shop_name_and_prices_are_drawn_again_from_the_generated_values(api, monkeypatch):
    drawn = []
    real = price_table_image.price_sheet

    def record(image, priced, brand="", layout_sets=None):
        drawn.append(([price for _, price in priced], brand))
        return real(image, priced, brand, layout_sets=layout_sets)

    monkeypatch.setattr(price_table_image, "price_sheet", record)
    price_table = make_price_table(api)
    edit(api, [("imagePrompt", "배경만 밝게")], [price_table])
    assert drawn == [(["4.0"] * 3, STORE_FIELDS["shop"])] * 2


def test_shop_name_or_price_change_is_rejected_before_paying_for_an_image(api, model):
    price_table = make_price_table(api)
    model.label_answer["changes_labels"] = True
    assert error_of(edit(api, [("imagePrompt", "가격을 5만원으로")], [price_table])) == (
        400, "PRICE_TABLE_NOT_EDITABLE", "imagePrompt")
    assert model.edit_calls == []


def test_edited_price_table_can_be_edited_again(api, model):
    price_table = make_price_table(api)
    _, _, body = edit(api, [("imagePrompt", "배경만 밝게")], [price_table])
    once = request(api + body["result"]["url"])[2]

    assert has_badges(edited_image(api, edit(api, [("imagePrompt", "배경을 분홍색으로")], [once])))
    sent = Image.open(io.BytesIO(model.edit_calls[1][1]["image"][0][1])).convert("RGB")
    assert not has_badges(sent)


def test_nail_tip_edit_does_not_check_for_label_changes(api, model):
    assert edit(api, [("imagePrompt", "가격표 느낌의 배경")], [PHOTO])[0] == 200
    assert model.label_checks == []


def test_failed_price_table_drawing_stops_before_paying_for_images(api, model, monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(price_table_image, "price_sheet", fail)
    assert error_of(generate(api, PROMPT, [PHOTO])) == (502, "GENERATION_FAILED", None)
    assert model.scene_calls == []


def test_price_table_can_still_be_posted(api):
    _, _, body = generate(api, PROMPT, [PHOTO])
    price_table = request(api + body["results"][0]["url"])[2]
    assert copy(api, [price_table])[0] == 200


# ---------------------------------------------------------------- AI-04 처리 중 중지
REQUEST_ID = "c139af41-16d1-40f8-b61e-bf60d4f1da34"


def wait_until(condition, seconds: float = 5) -> None:
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "기다린 상태가 오지 않았습니다"
        time.sleep(0.02)


def in_background(send) -> tuple[threading.Thread, dict]:
    outcome = {}
    thread = threading.Thread(target=lambda: outcome.update(response=send()))
    thread.start()
    return thread, outcome


def test_cancel_stops_generation_after_the_running_calls(api, model, monkeypatch):
    jobs = []
    real = banner.BannerJob.run_all
    monkeypatch.setattr(banner.BannerJob, "run_all", lambda job: (jobs.append(job), real(job)))
    model.scene_delay = 1
    thread, outcome = in_background(lambda: generate_with_id(api, REQUEST_ID, PROMPT))
    wait_until(lambda: model.scene_calls)

    assert cancel(api, REQUEST_ID)[1]["status"] == "cancelled"
    thread.join(timeout=2)
    assert not thread.is_alive()
    status, body = outcome["response"]
    assert (status, body["error"]["code"]) == (504, "TIMEOUT")
    assert jobs[0].cancel_event.is_set()
    # 이미 보낸 호출(처리 자리 2개)은 끝나지만, 자리를 기다리던 세 번째 세트는 호출하지 않는다.
    time.sleep(1.5)
    assert len(model.scene_calls) == 2


def test_timeout_also_skips_sets_still_waiting_for_a_slot(api, model, monkeypatch):
    monkeypatch.setitem(common_generation.SERVER_TIMEOUT_SECONDS, common_generation.IMAGES, 1)
    model.scene_delay = 1.5
    assert error_of(generate(api, PROMPT, [PHOTO])) == (504, "TIMEOUT", None)
    time.sleep(2)
    assert len(model.scene_calls) == 2


def test_cancel_during_price_reading_starts_no_image_work(api, model):
    reading = threading.Event()
    real = model.read_prices

    def slow_read(text):
        reading.set()
        time.sleep(0.5)
        return real(text)

    model.read_prices = slow_read
    thread, outcome = in_background(lambda: generate_with_id(api, REQUEST_ID, PROMPT))
    reading.wait(5)
    assert cancel(api, REQUEST_ID)[1]["status"] == "cancelled"
    thread.join()

    assert outcome["response"][0] == 504
    assert model.sheet_calls == [] and model.scene_calls == []


def test_cancel_between_label_check_and_price_table_edit_skips_the_image_call(api, model):
    price_table = make_price_table(api)
    real = model._luna_json

    checking = threading.Event()

    def slow_check(*args, **kwargs):
        checking.set()
        time.sleep(0.5)
        return real(*args, **kwargs)

    model._luna_json = slow_check
    ApiHandler.generator = ModelGenerator(model)
    fields = [("imagePrompt", "배경만 밝게"), ("requestId", REQUEST_ID)]
    thread, outcome = in_background(lambda: edit(api, fields, [price_table]))
    checking.wait(5)
    assert cancel(api, REQUEST_ID)[1]["status"] == "cancelled"
    thread.join()

    assert error_of(outcome["response"]) == (504, "TIMEOUT", None)
    assert model.edit_calls == []
