"""Instagram OAuth 토큰 교환과 미디어 게시를 처리합니다."""

import json
import os
import re
from dataclasses import dataclass
from http.client import HTTPException
from io import BytesIO
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from cryptography.fernet import Fernet, InvalidToken
from PIL import Image, ImageOps

GRAPH = "https://graph.facebook.com"
STAGING_SECONDS = 600


class InstagramError(Exception):
    """클라이언트에 표시할 인스타그램 오류를 담습니다."""

    def __init__(self, code, message, status=502):
        super().__init__(message)
        self.code = code
        self.status = status


@dataclass(frozen=True)
class Instagram:
    """한 Meta 앱의 설정과 토큰 암호화 키를 사용합니다."""

    app_id: str
    secret: str
    config_id: str
    origin: str
    version: str
    cipher: Fernet

    # 권한 부여와 코드 교환에 같은 콜백 주소를 사용합니다.
    @property
    def callback(self):
        return f"{self.origin}/api/instagram/callback"

    # 로그인과 게시 API의 서버 전용 설정을 확인합니다.
    @classmethod
    def configured(cls):
        names = ("INSTAGRAM_APP_ID", "INSTAGRAM_APP_SECRET", "INSTAGRAM_CONFIG_ID", "INSTAGRAM_PUBLIC_URL",
                 "INSTAGRAM_API_VERSION", "INSTAGRAM_TOKEN_KEY")
        app_id, secret, config_id, origin, version, key = (os.environ.get(name, "") for name in names)
        try:
            public = urlsplit(origin)
            valid = public.scheme == "https" and public.netloc and public.username is None
            if not (valid and public.path in ("", "/") and not public.query and not public.fragment
                    and app_id.isdecimal() and config_id.isdecimal() and secret and re.fullmatch(r"v\d+\.\d+", version)):
                raise ValueError
            return cls(app_id, secret, config_id, origin.rstrip("/"), version, Fernet(key))
        except ValueError as error:
            raise InstagramError("INSTAGRAM_UNCONFIGURED", "인스타그램 연동 설정을 확인해 주세요.", 503) from error

    # 계정 연결에 필요한 최소 권한을 요청합니다.
    def authorize(self, state):
        return "https://www.facebook.com/dialog/oauth?" + urlencode({
            "client_id": self.app_id, "redirect_uri": self.callback, "response_type": "code",
            "config_id": self.config_id, "state": state, "prompt": "login",
        })

    # 서비스 계정과 연결을 시작한 브라우저를 일회성 상태로 묶습니다.
    def state_owner(self, cookie, supplied_state, owner):
        try:
            saved = self.cipher.decrypt(cookie.encode(), ttl=STAGING_SECONDS).decode()
        except (InvalidToken, ValueError) as error:
            raise InstagramError("INSTAGRAM_STATE", "인스타그램 연결을 다시 시작해 주세요.", 400) from error
        if not supplied_state or saved != f"{owner}:{supplied_state}":
            raise InstagramError("INSTAGRAM_STATE", "인스타그램 연결을 다시 시작해 주세요.", 400)

    # 시스템 사용자 토큰을 교환하고 공유된 인스타그램 계정 한 개를 확인합니다.
    def connect(self, code):
        graph = f"{GRAPH}/{self.version}"
        response = meta_json(f"{graph}/oauth/access_token", query={
            "client_id": self.app_id, "client_secret": self.secret,
            "redirect_uri": self.callback, "code": code,
        })
        token = required(response, "access_token")
        business = meta_json(f"{graph}/me", query={"fields": "client_business_id"}, token=token)
        business_id = required(business, "client_business_id")
        assigned = meta_json(f"{graph}/me/assigned_instagram_accounts",
                             query={"fields": "id,username", "limit": "2"}, token=token)
        accounts = assigned.get("data")
        if not isinstance(accounts, list):
            raise meta_failure()
        if len(accounts) != 1 or assigned.get("paging", {}).get("next"):
            raise InstagramError("INSTAGRAM_ACCOUNT_SELECTION", "인스타그램 계정 한 개만 선택해 다시 연결해 주세요.", 400)
        profile = accounts[0]
        if not isinstance(profile, dict) or not required(profile, "id").isdecimal():
            raise meta_failure()
        expires = response.get("expires_in", 0)
        if type(expires) is not int or expires < 0:
            raise meta_failure()
        return {
            "account_id": profile["id"], "username": required(profile, "username"),
            "token": self.cipher.encrypt(token.encode()).decode(), "ttl": expires or float("inf"),
            "business_id": business_id, "config_id": self.config_id,
        }

    # 설정 키가 바뀐 경우 기존 연결을 다시 인증하게 합니다.
    def read_token(self, encrypted):
        try:
            return self.cipher.decrypt(encrypted.encode()).decode()
        except InvalidToken as error:
            raise InstagramError("INSTAGRAM_RECONNECT", "인스타그램 계정을 다시 연결해 주세요.", 409) from error

    # JPEG를 개별 컨테이너로 만들고 선택한 순서대로 캐러셀을 조립합니다.
    def create_container(self, account, token, urls, caption):
        endpoint = f"{GRAPH}/{self.version}/{account}/media"
        if len(urls) == 1:
            return required(meta_json(endpoint, form={"image_url": urls[0], "caption": caption}, token=token), "id")
        children = [required(meta_json(endpoint, form={"image_url": url, "is_carousel_item": "true"},
                                       token=token), "id") for url in urls]
        return required(meta_json(endpoint, form={
            "media_type": "CAROUSEL", "children": ",".join(children), "caption": caption,
        }, token=token), "id")

    # 발행 가능한 상태를 확인한 뒤 마지막 게시 요청을 한 번만 보냅니다.
    def ready(self, container, token):
        deadline = monotonic() + 20
        while monotonic() < deadline:
            status = meta_json(f"{GRAPH}/{self.version}/{container}", query={"fields": "status_code"}, token=token)
            if status.get("status_code") == "FINISHED":
                return
            if status.get("status_code") != "IN_PROGRESS":
                raise meta_failure()
            sleep(1)
        raise InstagramError("INSTAGRAM_PROCESSING", "이미지 처리가 지연됐습니다. 잠시 후 다시 시도해 주세요.", 504)

    # Meta가 반환한 게시물 ID를 받습니다.
    def publish(self, account, token, container):
        return required(meta_json(f"{GRAPH}/{self.version}/{account}/media_publish",
                                  form={"creation_id": container}, token=token), "id")


# 공급자 상세 응답이나 인증정보를 사용자에게 전달하지 않습니다.
def meta_failure():
    return InstagramError("INSTAGRAM_FAILED", "인스타그램 요청에 실패했습니다. 계정 상태를 확인해 주세요.")


# 성공 응답에 필요한 텍스트 필드를 확인합니다.
def required(data, name):
    value = data.get(name)
    if not isinstance(value, str) or not value:
        raise meta_failure()
    return value


# Meta 요청을 제한된 시간 안에 처리하고 JSON 응답을 확인합니다.
def meta_json(url, *, query=None, form=None, token=None):
    if query:
        url += "?" + urlencode(query)
    headers = {"User-Agent": "OneCutNail/1.0"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = urlencode(form).encode() if form is not None else None
    try:
        with urlopen(Request(url, data=body, headers=headers), timeout=8) as response:
            result = json.loads(response.read(64 * 1024))
    except HTTPError as error:
        with error:
            if error.code == 429:
                raise InstagramError("INSTAGRAM_RATE_LIMIT", "인스타그램 요청이 많습니다. 잠시 후 다시 시도해 주세요.", 429) from None
        raise meta_failure() from None
    except (URLError, OSError, ValueError, HTTPException):
        raise meta_failure() from None
    if not isinstance(result, dict) or "error" in result:
        raise meta_failure()
    return result


# 원본 PNG는 보존하고 Meta용 정사각 JPEG를 흰 배경에 담습니다.
def to_jpeg(content):
    try:
        with Image.open(BytesIO(content)) as source:
            tile = ImageOps.contain(source.convert("RGBA"), (1080, 1080))
            canvas = Image.new("RGB", (1080, 1080), "white")
            canvas.paste(tile, ((1080 - tile.width) // 2, (1080 - tile.height) // 2), tile)
            output = BytesIO()
            canvas.save(output, "JPEG", quality=90)
            return output.getvalue()
    except (OSError, Image.DecompressionBombError) as error:
        raise InstagramError("INVALID_IMAGE", "게시 이미지를 JPEG로 변환하지 못했습니다.", 400) from error
