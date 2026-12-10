"""목업 API 서버를 실제로 띄워서 생성 요청 → 결과 다운로드 흐름을 확인하는 테스트."""

import json
import threading
import time
import urllib.error
import urllib.request
import uuid
from http.server import ThreadingHTTPServer

import pytest

from src.pipelines.serving.common import generation as common_generation
from src.pipelines.serving.common import signed_url
from src.pipelines.serving.common.http_api import ApiHandler
from src.pipelines.serving.mock import generation
from tests.serving.test_mock_validation import make_jpeg, make_png

STORE_FIELDS = {
    "shop": "오라네일",
    "instagramId": "ora_nail",
    "businessHours": "화~일 11:00–20:00 / 월 휴무",
    "booking": "https://example.com/reserve",
}
PROMPT = "겨울 분위기의 12월 이달의 아트를 만들어 주세요."


@pytest.fixture(scope="module")
def server_url():
    server = ThreadingHTTPServer(("127.0.0.1", 0), ApiHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


@pytest.fixture
def api(server_url, monkeypatch):
    """테스트마다 빈 결과 저장소를 쓰고, 목업 대기 시간은 0초로 줄인다."""
    monkeypatch.setattr(generation, "MOCK_DELAY_SECONDS", 0)
    ApiHandler.generator = generation.MockGenerator()
    return server_url


def encode_form(
    fields: list[tuple[str, str]], images: list[bytes], file_field: str = "images"
) -> tuple[bytes, str]:
    """같은 이름의 필드를 여러 번 보낼 수 있도록 (이름, 값) 목록을 받는다.

    file_field는 이미지를 담을 요청 필드 이름이다. /edit은 image를 쓴다.
    """
    boundary = uuid.uuid4().hex
    parts = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
        for name, value in fields
    ]
    for number, image in enumerate(images, start=1):
        header = (
            f"--{boundary}\r\nContent-Disposition: form-data; "
            f'name="{file_field}"; filename="nail-{number}.png"\r\nContent-Type: image/png\r\n\r\n'
        )
        parts.append(header.encode() + image + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def request(url: str, data: bytes | None = None, headers: dict | None = None):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    try:
        with urllib.request.urlopen(req) as response:
            return response.status, response.headers, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.headers, error.read()


def generate(api: str, prompt: str = PROMPT, images: list[bytes] | None = None, path: str = "/generate"):
    images = [make_png(1024, 1024)] if images is None else images
    body, content_type = encode_form([*STORE_FIELDS.items(), ("prompt", prompt)], images)
    status, headers, raw = request(api + path, body, {"Content-Type": content_type})
    return status, headers, json.loads(raw)


def copy(api: str, images: list[bytes] | None = None):
    """웹 백엔드처럼 매장 정보와 게시할 이미지만 보낸다. 프롬프트는 보내지 않는다."""
    images = [make_png(1024, 1024)] if images is None else images
    body, content_type = encode_form(list(STORE_FIELDS.items()), images)
    status, headers, raw = request(api + "/copy", body, {"Content-Type": content_type})
    return status, headers, json.loads(raw)


def edit(
    api: str, fields: list[tuple[str, str]], images: list[bytes] | None = None, file_field: str = "image"
):
    images = [make_png(1024, 1024)] if images is None else images
    body, content_type = encode_form(fields, images, file_field)
    status, headers, raw = request(api + "/edit", body, {"Content-Type": content_type})
    return status, headers, json.loads(raw)


def test_generate_returns_price_table_first_then_nail_tips(api):
    status, _, body = generate(api, images=[make_jpeg(4032, 3024)])
    assert status == 200
    assert [result["type"] for result in body["results"]] == ["price_table"] + ["nail_tip"] * 12
    assert set(body["timing_ms"]) == {"wait", "run", "total"}

    status, headers, png = request(api + body["results"][0]["url"])
    assert (status, headers["Content-Type"]) == (200, "image/png")
    assert png.startswith(b"\x89PNG")


@pytest.mark.parametrize(
    ("prompt", "images", "code", "field"),
    [
        ("가" * 201, None, "PROMPT_TOO_LONG", "prompt"),
        (PROMPT, [], "PHOTO_COUNT", "images"),
        (PROMPT, [make_png(1024, 1024)] * 2, "PHOTO_COUNT", "images"),
        (PROMPT, [b"GIF89a"], "UNSUPPORTED_FORMAT", "images"),
    ],
)
def test_invalid_input_is_rejected_with_400_and_field(api, prompt, images, code, field):
    status, _, body = generate(api, prompt, images)
    assert (status, body["error"]["code"], body["error"]["field"]) == (400, code, field)


def test_200_char_prompt_is_accepted(api):
    assert generate(api, "가" * 200 + " ")[0] == 200


@pytest.mark.parametrize("prompt", ["", "   "])
def test_generate_still_requires_prompt(api, prompt):
    status, _, body = generate(api, prompt)
    assert (status, body["error"]["code"], body["error"]["field"]) == (400, "EMPTY_PROMPT", "prompt")


def test_copy_works_without_prompt(api):
    status, _, body = copy(api, images=[make_png(1024, 1024)] * 3)
    assert status == 200
    assert set(body) == {"timing_ms", "caption", "hashtags"}


@pytest.mark.parametrize("prompt", ["", "   ", "가" * 201])
def test_copy_does_not_check_prompt_even_if_sent(api, prompt):
    assert generate(api, prompt, path="/copy")[0] == 200


def test_copy_caption_includes_all_store_fields(api):
    caption = copy(api)[2]["caption"]
    for value in STORE_FIELDS.values():
        assert value in caption


@pytest.mark.parametrize("count", [0, 14])
def test_copy_rejects_wrong_image_count(api, count):
    status, _, body = copy(api, images=[make_png(1024, 1024)] * count)
    assert (status, body["error"]["code"], body["error"]["field"]) == (400, "PHOTO_COUNT", "images")


def test_edit_returns_one_downloadable_result(api):
    status, _, body = edit(api, [("commonPrompt", "배경을 더 밝게 바꿔 주세요.")])
    assert status == 200
    assert set(body) == {"generation_id", "timing_ms", "result", "results_expire_in_seconds"}

    status, headers, png = request(api + body["result"]["url"])
    assert (status, headers["Content-Type"]) == (200, "image/png")
    assert png.startswith(b"\x89PNG")


@pytest.mark.parametrize(
    "fields",
    [
        [("commonPrompt", "배경을 더 밝게")],
        [("imagePrompt", "글리터를 더 반짝이게")],
        [("commonPrompt", "밝게"), ("imagePrompt", "반짝이게")],
    ],
)
def test_edit_accepts_common_or_individual_prompt(api, fields):
    assert edit(api, fields)[0] == 200


@pytest.mark.parametrize(
    ("fields", "images", "code", "field"),
    [
        ([], None, "EMPTY_PROMPT", "commonPrompt"),
        ([("commonPrompt", "밝게"), ("imagePrompt", " ")], None, "EMPTY_PROMPT", "imagePrompt"),
        ([("imagePrompt", "가" * 201)], None, "PROMPT_TOO_LONG", "imagePrompt"),
        ([("commonPrompt", "밝게")], [make_png(1024, 1024)] * 2, "PHOTO_COUNT", "image"),
        ([("commonPrompt", "밝게")], [b"GIF89a"], "UNSUPPORTED_FORMAT", "image"),
    ],
)
def test_edit_rejects_invalid_input(api, fields, images, code, field):
    status, _, body = edit(api, fields, images)
    assert (status, body["error"]["code"], body["error"]["field"]) == (400, code, field)


def test_edit_takes_image_not_images(api):
    """/generate·/copy의 images로 보내면 수정할 이미지가 없는 것으로 본다."""
    status, _, body = edit(api, [("commonPrompt", "밝게")], file_field="images")
    assert (status, body["error"]["code"], body["error"]["field"]) == (400, "PHOTO_COUNT", "image")


@pytest.mark.parametrize("name", ["commonPrompt", "imagePrompt"])
def test_edit_marker_forces_failure_in_either_prompt(api, name):
    status, _, body = edit(api, [(name, "밝게 [mock:failed]")])
    message = "광고를 수정하지 못했습니다. 다시 시도해 주세요."
    assert (status, body) == (502, {"error": {"code": "GENERATION_FAILED", "field": None, "message": message}})


@pytest.mark.parametrize(
    ("path", "marker", "status", "body"),
    [
        ("/generate", "[mock:failed]", 502, ("GENERATION_FAILED", "광고를 만들지 못했습니다. 다시 시도해 주세요.")),
        ("/copy", "[mock:failed]", 502, ("GENERATION_FAILED", "광고 문구를 만들지 못했습니다. 다시 시도해 주세요.")),
        ("/generate", "[mock:timeout]", 504, ("TIMEOUT", "처리 시간이 800초를 넘었습니다. 다시 시도해 주세요.")),
        ("/copy", "[mock:timeout]", 504, ("TIMEOUT", "처리 시간이 120초를 넘었습니다. 다시 시도해 주세요.")),
    ],
)
def test_prompt_marker_forces_failure(api, path, marker, status, body):
    code, message = body
    result = generate(api, f"{PROMPT} {marker}", path=path)
    assert (result[0], result[2]) == (status, {"error": {"code": code, "field": None, "message": message}})


def test_edit_timeout_message_shows_the_edit_limit(api):
    status, _, body = edit(api, [("commonPrompt", "밝게 [mock:timeout]")])
    message = "처리 시간이 300초를 넘었습니다. 다시 시도해 주세요."
    assert (status, body) == (504, {"error": {"code": "TIMEOUT", "field": None, "message": message}})


@pytest.mark.parametrize(
    ("kind", "send"),
    [
        (common_generation.IMAGES, generate),
        (common_generation.EDIT, lambda api: edit(api, [("commonPrompt", "밝게")])),
        (common_generation.COPY, copy),
    ],
)
def test_request_over_its_own_server_limit_times_out(api, monkeypatch, kind, send):
    monkeypatch.setattr(generation, "MOCK_DELAY_SECONDS", 1)
    monkeypatch.setitem(common_generation.SERVER_TIMEOUT_SECONDS, kind, 0.05)
    status, _, body = send(api)
    assert (status, body["error"]["code"]) == (504, "TIMEOUT")


def start_in_background(target, *args) -> threading.Thread:
    thread = threading.Thread(target=target, args=args)
    thread.start()
    return thread


def test_second_generate_is_rejected_without_waiting(api, monkeypatch):
    monkeypatch.setattr(generation, "MOCK_DELAY_SECONDS", 1)
    running = start_in_background(generate, api)
    time.sleep(0.3)

    status, headers, body = generate(api)
    assert (status, body["error"]["code"], headers["Retry-After"]) == (429, "QUEUE_FULL", "60")
    running.join()
    assert generate(api)[0] == 200


def send_edit(api: str):
    return edit(api, [("commonPrompt", "밝게")])


@pytest.mark.parametrize(
    ("running_request", "new_request"),
    [(generate, send_edit), (generate, copy), (send_edit, copy), (copy, send_edit)],
)
def test_generate_edit_and_copy_do_not_wait_for_each_other(api, monkeypatch, running_request, new_request):
    monkeypatch.setattr(generation, "MOCK_DELAY_SECONDS", 1)
    running = start_in_background(running_request, api)
    time.sleep(0.3)

    status, _, body = new_request(api)
    assert status == 200
    assert body["timing_ms"]["wait"] < 300
    running.join()


@pytest.mark.parametrize("send", [send_edit, copy])
def test_edit_and_copy_reject_the_fourth_request(api, monkeypatch, send):
    monkeypatch.setattr(generation, "MOCK_DELAY_SECONDS", 1)
    waiting = [start_in_background(send, api) for _ in range(3)]
    time.sleep(0.3)

    status, headers, body = send(api)
    assert (status, body["error"]["code"], headers["Retry-After"]) == (429, "QUEUE_FULL", "10")
    for thread in waiting:
        thread.join()


def test_download_url_expires_and_rejects_tampering(api, monkeypatch):
    url = generate(api)[2]["results"][0]["url"]
    status, _, raw = request(api + url.replace("signature=", "signature=0"))
    assert (status, json.loads(raw)["error"]["code"]) == (403, "INVALID_SIGNATURE")

    monkeypatch.setattr(signed_url, "URL_TTL_SECONDS", -1)
    expired_url = generate(api)[2]["results"][0]["url"]
    status, _, raw = request(api + expired_url)
    assert (status, json.loads(raw)["error"]["code"]) == (403, "URL_EXPIRED")


def test_result_is_removed_after_retention(api, monkeypatch):
    url = generate(api)[2]["results"][0]["url"]
    monkeypatch.setattr(common_generation, "RESULT_TTL_SECONDS", 0)
    status, _, raw = request(api + url)
    assert (status, json.loads(raw)["error"]["code"]) == (404, "RESULT_NOT_FOUND")


def test_json_body_is_rejected(api):
    status, _, raw = request(f"{api}/generate", b"{}", {"Content-Type": "application/json"})
    message = "요청 형식이 올바르지 않습니다. multipart/form-data로 보내 주세요."
    assert (status, json.loads(raw)) == (415, {"error": {"code": "INVALID_FORM", "field": None, "message": message}})


def test_oversized_body_is_rejected_before_reading(api):
    headers = {"Content-Type": "multipart/form-data; boundary=x", "Content-Length": str(10**9)}
    status, _, raw = request(f"{api}/generate", b"--x--", headers)
    message = "요청 크기가 너무 큽니다. 용량이 더 작은 사진으로 다시 시도해 주세요."
    assert (status, json.loads(raw)) == (413, {"error": {"code": "BODY_TOO_LARGE", "field": None, "message": message}})


@pytest.mark.parametrize("path", ["/api/unknown", "/api/jobs/generate"])
def test_unknown_path_returns_404(api, path):
    status, _, raw = request(api + path, b"")
    assert (status, json.loads(raw)["error"]["code"]) == (404, "NOT_FOUND")


@pytest.mark.parametrize(
    ("prompt", "status"),
    [
        ("가격을 5만원으로 바꿔 주세요", 400),
        ("매장 이름을 바꿔 주세요", 400),
        ("배경만 밝게 해 주세요", 200),
        ("가격은 그대로 두고 배경만 밝게", 200),
    ],
)
def test_mock_rejects_only_shop_name_and_price_changes_on_the_price_table(api, prompt, status):
    _, _, body = generate(api)
    price_table, nail_tip = (request(api + result["url"])[2] for result in body["results"][:2])

    assert edit(api, [("imagePrompt", prompt)], [price_table])[0] == status
    assert edit(api, [("imagePrompt", prompt)], [nail_tip])[0] == 200


def test_mock_label_change_error_points_at_the_prompt(api):
    price_table = request(api + generate(api)[2]["results"][0]["url"])[2]
    _, _, body = edit(api, [("imagePrompt", "가격을 올려 주세요")], [price_table])
    assert (body["error"]["code"], body["error"]["field"]) == ("PRICE_TABLE_NOT_EDITABLE", "imagePrompt")


def test_mock_edited_price_table_is_still_a_price_table(api):
    price_table = request(api + generate(api)[2]["results"][0]["url"])[2]
    edited_url = edit(api, [("imagePrompt", "배경만 밝게")], [price_table])[2]["result"]["url"]
    edited = request(api + edited_url)[2]
    assert edit(api, [("imagePrompt", "가격을 올려 주세요")], [edited])[0] == 400


# ---------------------------------------------------------------- AI-04 중지 요청
REQUEST_ID = "c139af41-16d1-40f8-b61e-bf60d4f1da34"


def generate_with_id(api: str, request_id: str | None, prompt: str = PROMPT):
    fields = [*STORE_FIELDS.items(), ("prompt", prompt)]
    if request_id is not None:
        fields.append(("requestId", request_id))
    body, content_type = encode_form(fields, [make_png(1024, 1024)])
    status, _, raw = request(api + "/generate", body, {"Content-Type": content_type})
    return status, json.loads(raw)


def edit_with_id(api: str, request_id: str | None):
    fields = [("commonPrompt", "밝게")]
    if request_id is not None:
        fields.append(("requestId", request_id))
    status, _, body = edit(api, fields)
    return status, body


def cancel(api: str, request_id: str):
    status, _, raw = request(f"{api}/requests/{request_id}/cancel", b"", {})
    return status, json.loads(raw)


@pytest.mark.parametrize("send", [generate_with_id, edit_with_id])
def test_request_id_is_accepted_and_optional_until_required(api, send):
    assert send(api, str(uuid.uuid4()))[0] == 200
    assert send(api, None)[0] == 200


@pytest.mark.parametrize("send", [generate_with_id, edit_with_id])
@pytest.mark.parametrize("request_id", ["abc", "", "c139af4116d140f8b61ebf60d4f1da34"])
def test_bad_request_id_is_rejected_before_generation(api, send, request_id):
    status, body = send(api, request_id)
    assert (status, body["error"]["code"], body["error"]["field"]) == (400, "INVALID_REQUEST_ID", "requestId")


@pytest.mark.parametrize("send", [generate_with_id, edit_with_id])
def test_missing_request_id_is_rejected_once_required(api, monkeypatch, send):
    monkeypatch.setattr(ApiHandler, "require_request_id", True)
    status, body = send(api, None)
    assert (status, body["error"]["code"], body["error"]["field"]) == (400, "INVALID_REQUEST_ID", "requestId")
    assert send(api, str(uuid.uuid4()))[0] == 200


def test_cancel_of_unknown_request_returns_404(api):
    status, body = cancel(api, REQUEST_ID)
    assert (status, body["error"]["code"], body["error"]["field"]) == (404, "REQUEST_NOT_FOUND", None)


def test_cancel_with_bad_id_returns_400(api):
    status, body = cancel(api, "not-a-uuid")
    assert (status, body["error"]["code"], body["error"]["field"]) == (400, "INVALID_REQUEST_ID", "requestId")


def test_cancel_stops_running_generation_and_original_ends_with_timeout(api, monkeypatch):
    monkeypatch.setattr(generation, "MOCK_DELAY_SECONDS", 5)
    outcome = {}
    running = start_in_background(lambda: outcome.update(result=generate_with_id(api, REQUEST_ID)))
    time.sleep(0.3)

    started = time.monotonic()
    assert cancel(api, REQUEST_ID) == (200, {"requestId": REQUEST_ID, "status": "cancelled"})
    running.join()
    assert time.monotonic() - started < 2
    status, body = outcome["result"]
    assert (status, body["error"]["code"], body["error"]["field"]) == (504, "TIMEOUT", None)
    # 같은 ID로 다시 보내도 같은 응답
    assert cancel(api, REQUEST_ID) == (200, {"requestId": REQUEST_ID, "status": "cancelled"})


def test_cancel_of_queued_edit_ends_it_without_waiting_for_its_turn(api, monkeypatch):
    monkeypatch.setattr(generation, "MOCK_DELAY_SECONDS", 3)
    first = start_in_background(edit_with_id, api, str(uuid.uuid4()))
    time.sleep(0.3)
    outcome = {}
    queued = start_in_background(lambda: outcome.update(result=edit_with_id(api, REQUEST_ID)))
    time.sleep(0.3)

    started = time.monotonic()
    assert cancel(api, REQUEST_ID)[1]["status"] == "cancelled"
    queued.join()
    assert time.monotonic() - started < 1
    assert outcome["result"][0] == 504
    first.join()


@pytest.mark.parametrize("prompt", [PROMPT, f"{PROMPT} {generation.FAILED_MARKER}"])
def test_cancel_after_the_request_ended_is_already_finished(api, prompt):
    generate_with_id(api, REQUEST_ID, prompt)
    assert cancel(api, REQUEST_ID) == (200, {"requestId": REQUEST_ID, "status": "already_finished"})


def test_request_id_is_forgotten_after_retention(api, monkeypatch):
    generate_with_id(api, REQUEST_ID)
    monkeypatch.setattr(common_generation, "RESULT_TTL_SECONDS", -1)
    assert cancel(api, REQUEST_ID)[0] == 404
