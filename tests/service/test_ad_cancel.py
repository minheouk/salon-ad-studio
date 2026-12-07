"""모의 서빙으로 자동 중지와 묶음 수정 롤백을 검증합니다."""

import json
from contextlib import contextmanager
from http import HTTPStatus
from threading import Event, Thread
from unittest.mock import MagicMock, Mock
from urllib.error import HTTPError
from uuid import UUID, uuid4

import pytest

from src.pipelines.service.backend.auth import AuthError
from src.pipelines.service.backend.model_api import ModelAPI, ModelError, generation_timeout
from src.pipelines.service.backend.web import WebHandler, ad_requests


# HTTP 처리기로 들어온 요청과 저장 트랜잭션을 실제 서버 없이 관찰합니다.
@pytest.fixture
def handler():
    request = object.__new__(WebHandler)
    request.store = MagicMock()
    request.model = Mock()
    request.browser_owner = Mock(return_value="owner")
    request.reply = Mock()
    request.reply_error = Mock()

    @contextmanager
    def request_store():
        yield request.browser_owner()

    request.request_store = request_store
    yield request
    ad_requests.clear()


# 이미 쓰기 잠금을 보유한 작업이 있어도 취소하고 늦은 결과를 롤백합니다.
def test_cancel_bypasses_store_and_discards_late_result(handler):
    started, cancelled, release = Event(), Event(), Event()
    request_id = str(uuid4())
    calls = []

    def generate(*args, request_id):
        calls.append(request_id)
        started.set()
        assert release.wait(5)
        return "late result"

    def work(fields):
        return handler.call_ad_model(generate, fields, generate=True)

    handler.model.cancel.side_effect = lambda _: cancelled.set()
    thread = Thread(target=handler.run_api, args=(work,), kwargs={"ad_inputs": lambda: {"request_id": request_id}})
    thread.start()
    try:
        assert started.wait(5)
        cancel = object.__new__(WebHandler)
        cancel.browser_owner = Mock(side_effect=[AuthError(401, "unauthorized"), "other", "owner", "owner"])
        cancel.request_store = Mock(side_effect=AssertionError("Cancel must not open the store"))
        cancel.reply, cancel.reply_error = Mock(), Mock()
        for _ in range(4):
            cancel.run_ad(f"/api/ads/requests/{request_id}/cancel")
        assert [call.args[0].status for call in cancel.reply_error.call_args_list] == [401, 404]
        assert cancel.reply.call_count == 2
        assert all(call.args == (HTTPStatus.ACCEPTED, b"") for call in cancel.reply.call_args_list)
        assert cancelled.wait(5)
        handler.model.cancel.assert_called_once_with(request_id)
        assert calls == [request_id]
    finally:
        release.set()
        thread.join(5)
    assert not thread.is_alive()
    assert handler.reply_error.call_args.args[0].body["code"] == "GENERATION_TIMEOUT"
    assert handler.store.db.transaction.return_value.__exit__.call_args.args[0] is ModelError
    cancel.browser_owner.side_effect = None
    cancel.browser_owner.return_value = "owner"
    cancel.run_ad(f"/api/ads/requests/{request_id}/cancel")
    assert cancel.reply.call_count == 3
    handler.model.cancel.assert_called_once()


# 두 번째 장의 504는 앞선 저장까지 취소하고 세 번째 호출을 차단합니다.
def test_batch_timeout_rolls_back_all_images(handler):
    request_id = str(uuid4())
    items = [{"image_id": f"image-{index}", "type": "nail_tip"} for index in range(3)]
    source = {"result_id": "result", "results": items, "edit_turns": [{"common_prompt": "기존"}]}
    handler.session = Mock(return_value={"edits": 1, "fields": "{}", "result": json.dumps(source)})
    handler.store.image.return_value = {"chat_id": "chat", "kind": "nail_tip", "content": b"old"}
    attempted_cancel = Event()
    handler.model.edit.side_effect = [b"first success", generation_timeout()]
    handler.model.cancel.side_effect = lambda _: attempted_cancel.set()
    handler.read_json = lambda: {
        "request_id": request_id, "session_id": "chat", "common_prompt": "테스트", "images": items,
    }

    handler.run_ad("/api/ads/edit")

    sent = [call.kwargs["request_id"] for call in handler.model.edit.call_args_list]
    assert len(set(sent)) == 2 and request_id not in sent
    assert all(str(UUID(value)) == value for value in sent)
    assert attempted_cancel.wait(5)
    handler.model.cancel.assert_called_once_with(sent[1])
    handler.store.save_image.assert_called_once()
    handler.store.result.assert_not_called()
    assert json.loads(handler.session.return_value["result"]) == source
    assert handler.store.db.transaction.return_value.__exit__.call_args.args[0] is ModelError
    error = handler.reply_error.call_args.args[0]
    assert (error.status, error.body["code"]) == (504, "GENERATION_TIMEOUT")


# 이전 프런트의 생성·수정 요청도 서버에서 발급한 UUID로 처리합니다.
@pytest.mark.parametrize("endpoint", ["generate", "edit"])
def test_missing_request_id_uses_server_uuid(handler, endpoint):
    handler.generation_inputs = lambda: ({}, b"photo", "image/png")
    handler.read_json = lambda: {}
    model_call = Mock(return_value={"ok": True})
    setattr(handler, endpoint, lambda inputs: handler.call_ad_model(model_call, inputs, generate=endpoint == "generate"))

    handler.run_ad(f"/api/ads/{endpoint}")

    sent = model_call.call_args.kwargs["request_id"]
    assert str(UUID(sent)) == sent
    handler.reply.assert_called_once_with(HTTPStatus.OK, b'{"ok": true}')
    handler.reply_error.assert_not_called()


# 값이 포함된 요청은 형식이 틀리면 저장 트랜잭션 시작 전에 거절합니다.
@pytest.mark.parametrize("value", ["", "invalid", None])
def test_invalid_request_id(handler, value):
    handler.read_json = lambda: {"request_id": value}

    handler.run_ad("/api/ads/edit")

    error = handler.reply_error.call_args.args[0]
    assert (error.status, error.body["field"]) == (400, "request_id")
    handler.store.lock_owner.assert_not_called()


# 서빙의 두 성공 상태와 404에 대해 본문 없는 POST를 한 번만 보냅니다.
@pytest.mark.parametrize("status", ["cancelled", "already_finished", None])
def test_serving_cancel_sends_one_empty_post(status, caplog):
    model = ModelAPI("http://model.invalid")
    model.opener = Mock()
    request_id = str(uuid4())
    if status is None:
        model.opener.open.side_effect = HTTPError("http://model.invalid", 404, "", None, None)
    else:
        response = MagicMock(status=200)
        response.read.return_value = json.dumps({"requestId": request_id, "status": status}).encode()
        model.opener.open.return_value = response
        response.__enter__.return_value = response

    model.cancel(request_id)

    model.opener.open.assert_called_once()
    assert ("HTTP 404" in caplog.text) == (status is None)
    assert "계약과 일치하지 않습니다" not in caplog.text
    request = model.opener.open.call_args.args[0]
    assert (request.get_method(), request.full_url, request.data) == (
        "POST", f"http://model.invalid/requests/{request_id}/cancel", None,
    )


# 생성과 단건 수정이 동일한 UUID 필드를 multipart로 보내는지 확인합니다.
@pytest.mark.parametrize("endpoint", ["generate", "edit"])
def test_serving_multipart_contains_request_id(endpoint):
    model = ModelAPI("http://model.invalid")
    model.download = Mock(return_value=b"png")
    request_id = str(uuid4())
    if endpoint == "generate":
        result = {"results": [{"type": "price_table"}, {"type": "nail_tip"}]}
        args = ({}, b"png", "image/png")
    else:
        result = {"result": {"url": "/result.png"}}
        args = (b"png", "", "색상 변경")
    model.fetch = Mock(return_value=("application/json", json.dumps(result).encode()))

    getattr(model, endpoint)(*args, request_id=request_id)

    request = model.fetch.call_args.args[0]
    assert request.full_url == f"http://model.invalid/{endpoint}"
    assert f'name="requestId"\r\n\r\n{request_id}\r\n'.encode() in request.data
