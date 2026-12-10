"""매장 정보와 이미지 수정의 웹 계약을 검증합니다."""

import json
from unittest.mock import Mock

import pytest

from src.pipelines.service.backend.web import ApiError, WebHandler

SHOP = {"shop": "원컷", "instagramId": "onecut", "businessHours": "10:00–18:00", "booking": "https://example.com"}


@pytest.fixture
def handler():
    web = object.__new__(WebHandler)
    web.store = Mock()
    web.model = Mock()
    return web


# 생성이 끝난 채팅에는 최신 저장 결과를 반환하고 데이터를 다시 쓰지 않습니다.
def test_generate_reuses_saved_result(handler):
    saved = {"session_id": "chat", "result_id": "result", "results": [{"image_id": "edited"}]}
    handler.generation_inputs = Mock(return_value=({"session_id": "chat"}, None))
    handler.ensure_chat = Mock(return_value={"result": json.dumps(saved), "edits": 3})

    assert handler.generate() == {**saved, "reused": True}
    handler.ensure_chat.assert_called_once_with("chat")
    handler.model.generate.assert_not_called()
    assert handler.store.mock_calls == []


# 매장 정보 저장은 기존 최초 프롬프트와 캡션을 보존합니다.
def test_submitted_fields_preserve_original_prompt(handler):
    draft = {"fields": {**SHOP, "prompt": "변경"}, "submittedFields": {**SHOP, "shop": " 새 매장 "}}
    current = {"draft": json.dumps({"publishDraft": {"caption": "기존 문구"}}),
               "fields": json.dumps({**SHOP, "prompt": "최초"})}

    handler.save_submitted_fields(draft, current)

    assert draft["submittedFields"] == {**SHOP, "shop": "새 매장", "prompt": "최초"}
    assert draft["publishDraft"] == {"caption": "기존 문구"}


# 가격표와 네일팁을 순서대로 호출하고 성공한 이미지만 같은 자리에 반영합니다.
def test_edit_partial_success_keeps_order_and_counts_once(handler):
    images = [{"image_id": "price", "type": "price_table"}, {"image_id": "nail", "type": "nail_tip"}]
    handler.session = Mock(return_value={
        "edits": 0, "fields": json.dumps(SHOP), "result": json.dumps({"result_id": "result", "results": images}),
    })
    handler.store.image.side_effect = [
        {"chat_id": "chat", "kind": "price_table", "content": b"old price"},
        {"chat_id": "chat", "kind": "nail_tip", "content": b"old nail"},
    ]
    handler.model.edit.return_value = b"edited nail"

    result = handler.edit_batch({"session_id": "chat", "common_prompt": "공통",
                                 "images": [{"image_id": "price"}, {"image_id": "nail", "image_prompt": "개별"}]})

    handler.model.edit.assert_called_once_with(b"old nail", "공통", "개별")
    assert result["results"][0]["error"]["field"] == "image_prompt"
    _, _, saved, count = handler.store.result.call_args.args
    assert count == 1
    assert saved["results"] == [images[0], result["results"][1]["image"]]
    assert saved["initial_results"] == result["initial_results"] == images
    assert saved["edit_turns"] == result["edit_turns"] == [{
        "common_prompt": "공통",
        "items": [
            {"index": 0, "prompt": "", "image": None},
            {"index": 1, "prompt": "개별", "image": result["results"][1]["image"]},
        ],
    }]


# 단건 가격표 수정에는 개별 지시만 전달합니다.
def test_price_table_does_not_receive_common_prompt(handler):
    handler.store.image.return_value = {"chat_id": "chat", "kind": "price_table", "content": b"price"}
    handler.model.edit.return_value = b"edited price"

    result = handler.edit_item("chat", ("price", "공통", "개별"), 1, {"price"})

    handler.model.edit.assert_called_once_with(b"price", "", "개별")
    assert result["type"] == "price_table"


# 게시 순서와 최신 매장 정보만 모델에 전달합니다.
def test_copy_uses_latest_shop_and_selected_order(handler):
    handler.session = Mock(return_value={
        "draft": json.dumps({"submittedFields": {**SHOP, "shop": "최신", "prompt": "최초"}}),
        "fields": json.dumps(SHOP),
    })
    tips = [f"tip-{index}" for index in range(12)]
    selected = [*tips[6:], "price", *tips[:6]]
    handler.read_json = Mock(return_value={"session_id": "chat", "image_ids": selected})
    handler.store.selected_images.return_value = {
        "price": {"kind": "price_table", "content": b"price"},
        **{tip: {"kind": "nail_tip", "content": tip.encode()} for tip in tips},
    }

    handler.copy()

    handler.model.copy.assert_called_once_with(
        {**SHOP, "shop": "최신"}, [tip.encode() for tip in tips[6:] + tips[:6]],
    )


# 가격표만 선택하면 서빙을 호출하기 전에 네일팁 선택을 안내합니다.
def test_copy_requires_nail_tip(handler):
    handler.session = Mock()
    handler.read_json = Mock(return_value={"session_id": "chat", "image_ids": ["price"]})
    handler.store.selected_images.return_value = {"price": {"kind": "price_table", "content": b"price"}}

    with pytest.raises(ApiError, match="네일팁"):
        handler.copy()

    handler.model.copy.assert_not_called()


# 신규 채팅만 한도를 적용하고 기존 채팅의 소유권을 확인합니다.
def test_session_limit_and_ownership(handler):
    handler.browser_owner = Mock(return_value="owner")
    handler.store.chat.return_value = None
    handler.store.list.return_value = [None] * 5

    with pytest.raises(ApiError) as limit:
        handler.ensure_chat("a" * 32)

    assert (limit.value.status, limit.value.body["code"]) == (409, "SESSION_LIMIT_REACHED")
    handler.store.chat.return_value = {"owner": "another"}
    with pytest.raises(ApiError) as other:
        handler.ensure_chat("b" * 32)

    assert other.value.status == 404
