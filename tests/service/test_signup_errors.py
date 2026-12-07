"""회원가입에서 공급자가 명시한 중복 오류만 구분하는지 검증합니다."""

from http import HTTPStatus
from io import BytesIO
from unittest.mock import Mock
from urllib.error import HTTPError

import pytest

from src.pipelines.service.backend import auth, web

SIGNUP_ERROR = "인증 코드를 보낼 수 없습니다. 이메일과 가입 여부를 확인해 주세요."


# 외부 호출 없이 서비스의 회원가입 응답을 확인할 수 있게 준비합니다.
@pytest.fixture
def signup(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://auth.example.invalid")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "test-key")
    provider = Mock()
    monkeypatch.setattr(auth, "urlopen", provider)
    handler = object.__new__(web.WebHandler)
    handler.auth_data = Mock(return_value=("test@example.invalid", {}))
    handler.reply = Mock()
    handler.reply_error = Mock()
    return handler, provider


# 명시적인 중복 코드만 별도 문구로 반환합니다.
@pytest.mark.parametrize(("body", "message"), [
    (b'{"error_code":"user_already_exists"}', "이미 가입된 이메일입니다. 로그인해 주세요."),
    (b'{"error_code":"email_exists"}', "이미 가입된 이메일입니다. 로그인해 주세요."),
    (b'{"error_code":"email_address_not_authorized"}', SIGNUP_ERROR),
    (b'{"msg":"User already registered"}', SIGNUP_ERROR),
    (b'invalid JSON', SIGNUP_ERROR),
])
def test_signup_error_message(signup, body, message):
    handler, provider = signup
    provider.side_effect = HTTPError("https://auth.example.invalid", 422, "", None, BytesIO(body))

    handler.run_auth(handler.signup)

    error = handler.reply_error.call_args.args[0]
    assert (error.status, str(error)) == (422, message)
    handler.reply.assert_not_called()


# 가입 여부를 숨기는 성공 응답은 기존 성공 흐름을 유지합니다.
def test_signup_with_obfuscated_success(signup):
    handler, provider = signup
    provider.return_value = BytesIO(b'{"id":"obfuscated","identities":[]}')

    handler.run_auth(handler.signup)

    handler.reply.assert_called_once_with(HTTPStatus.NO_CONTENT)
    handler.reply_error.assert_not_called()
