"""인스타그램 게시 요청의 계정, 순서, 문구와 파일 처리를 검증합니다."""

from io import BytesIO
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from PIL import Image

from src.pipelines.service.backend import instagram, web


@pytest.fixture
def meta():
    return instagram.Instagram("123", "secret", "456", "https://app.example", "v27.0", Fernet(Fernet.generate_key()))


# 통합 로그인 구성과 콜백 주소를 전달하고 상태 값으로 요청을 연결합니다.
def test_unified_login_url(meta):
    url = urlsplit(meta.authorize("state"))
    assert (url.netloc, url.path) == ("www.facebook.com", "/dialog/oauth")
    assert parse_qs(url.query) == {
        "client_id": ["123"], "config_id": ["456"], "redirect_uri": [meta.callback],
        "response_type": ["code"], "state": ["state"], "prompt": ["login"],
    }


# 시스템 사용자 토큰으로 실제 게시 대상 계정과 비즈니스 ID를 가져옵니다.
def test_unified_connect(monkeypatch, meta):
    transport = Mock(side_effect=[
        {"access_token": "system-token"}, {"client_business_id": "78"},
        {"data": [{"id": "90", "username": "onecut"}]},
    ])
    monkeypatch.setattr(instagram, "meta_json", transport)

    account = meta.connect("code")

    assert account["account_id"] == "90"
    assert account["username"] == "onecut"
    assert account["business_id"] == "78"
    assert account["config_id"] == "456"
    assert account["ttl"] == float("inf")
    assert meta.read_token(account["token"]) == "system-token"
    oauth, business, assigned = transport.call_args_list
    assert oauth.args == ("https://graph.facebook.com/v27.0/oauth/access_token",)
    assert oauth.kwargs["query"]["redirect_uri"] == meta.callback
    assert business.kwargs == {"query": {"fields": "client_business_id"}, "token": "system-token"}
    assert assigned.args == ("https://graph.facebook.com/v27.0/me/assigned_instagram_accounts",)
    assert assigned.kwargs["token"] == "system-token"


# 여러 계정이 공유되면 임의의 계정을 게시 대상으로 선택하지 않습니다.
def test_unified_rejects_multiple_accounts(monkeypatch, meta):
    transport = Mock(side_effect=[
        {"access_token": "system-token"}, {"client_business_id": "78"},
        {"data": [{"id": "90", "username": "onecut"}, {"id": "91", "username": "another"}]},
    ])
    monkeypatch.setattr(instagram, "meta_json", transport)

    with pytest.raises(instagram.InstagramError) as error:
        meta.connect("code")

    assert error.value.code == "INSTAGRAM_ACCOUNT_SELECTION"


# 캐러셀 자식과 캡션을 선택한 순서대로 한 게시물에 전달합니다.
def test_carousel_keeps_order_and_caption(monkeypatch, meta):
    transport = Mock(side_effect=[{"id": "nail"}, {"id": "price"}, {"id": "album"}])
    monkeypatch.setattr(instagram, "meta_json", transport)

    assert meta.create_container("123", "access", ["nail.jpg", "price.jpg"], "최종 문구 #네일") == "album"
    assert all(call.args == ("https://graph.facebook.com/v27.0/123/media",)
               for call in transport.call_args_list)
    forms = [call.kwargs["form"] for call in transport.call_args_list]
    assert forms == [
        {"image_url": "nail.jpg", "is_carousel_item": "true"},
        {"image_url": "price.jpg", "is_carousel_item": "true"},
        {"media_type": "CAROUSEL", "children": "nail,price", "caption": "최종 문구 #네일"},
    ]


# 한 장은 캡션을 이미지 컨테이너에 직접 넣습니다.
def test_single_post(monkeypatch, meta):
    transport = Mock(return_value={"id": "single"})
    monkeypatch.setattr(instagram, "meta_json", transport)

    assert meta.create_container("123", "access", ["only.jpg"], "문구") == "single"
    assert transport.call_args.kwargs["form"] == {"image_url": "only.jpg", "caption": "문구"}


# 연결을 시작한 세션과 다른 계정은 상태를 재사용할 수 없습니다.
def test_oauth_state_is_bound_to_owner(meta):
    encrypted = meta.cipher.encrypt(b"auth:owner:state").decode()
    meta.state_owner(encrypted, "state", "auth:owner")

    with pytest.raises(instagram.InstagramError):
        meta.state_owner(encrypted, "state", "auth:other")


# 게시용 사본만 JPEG로 변환하고 원본 규격을 보존합니다.
def test_image_becomes_square_jpeg():
    original = BytesIO()
    Image.new("RGBA", (300, 600), "pink").save(original, "PNG")

    with Image.open(BytesIO(instagram.to_jpeg(original.getvalue()))) as result:
        assert (result.format, result.size) == ("JPEG", (1080, 1080))


# 완료된 게시 요청은 Meta에 다시 보내지 않습니다.
def test_published_request_returns_previous_media_id():
    handler = object.__new__(web.WebHandler)
    handler.store = Mock()
    handler.browser_owner = Mock(return_value="auth:test")
    handler.read_json = Mock(return_value={"request_id": str(uuid4()), "caption": "문구"})
    handler.store.instagram_publication.return_value = {"media_id": "published"}
    handler.send_instagram_post = Mock()

    assert handler.publish_instagram() == {"media_id": "published"}
    handler.send_instagram_post.assert_not_called()


# 실제 게시 경로에는 선택한 가격표와 네일팁 12장과 제출한 게시글 문구가 전달됩니다.
@pytest.mark.parametrize("submitted", [
    "문구\n\n#네일",
    f"문구\n\n{web.INSTAGRAM_AI_NOTICE}#네일",
    f"{web.INSTAGRAM_AI_NOTICE}\n\n문구\n\n#네일\n\n{web.INSTAGRAM_AI_NOTICE}",
])
def test_publish_passes_all_selected_images_and_caption(submitted):
    handler = object.__new__(web.WebHandler)
    handler.store = Mock()
    handler.browser_owner = Mock(return_value="auth:test")
    handler.session = Mock()
    request_id = uuid4()
    tips = [f"tip-{index}" for index in range(12)]
    selected = [*tips[6:], "price", *tips[:6]]
    caption = f"{web.INSTAGRAM_AI_NOTICE}\n\n문구\n\n#네일"
    handler.read_json = Mock(return_value={
        "request_id": str(request_id), "caption": f"  {submitted}  ", "session_id": "chat", "image_ids": selected,
    })
    handler.store.instagram_publication.return_value = None
    account = {"config_id": "config", "expires": float("inf")}
    handler.store.instagram_account.return_value = account
    handler.store.selected_images.return_value = {
        "price": {"kind": "price_table", "content": b"price"},
        **{tip: {"kind": "nail_tip", "content": tip.encode()} for tip in tips},
    }
    handler.send_instagram_post = Mock(return_value={"media_id": "published"})

    assert handler.publish_instagram() == {"media_id": "published"}
    handler.send_instagram_post.assert_called_once_with(
        "auth:test", request_id, account, [image_id.encode() for image_id in selected],
        caption,
    )
