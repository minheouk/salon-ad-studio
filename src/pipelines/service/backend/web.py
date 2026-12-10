"""프런트엔드와 광고 작업 웹 API를 같은 주소에서 제공합니다."""

import argparse
import json
import os
import re
import struct
import zlib
from contextlib import contextmanager, nullcontext
from datetime import datetime
from email import policy
from email.parser import BytesParser
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from secrets import token_urlsafe
from threading import Event, Lock, Thread
from time import monotonic, time
from urllib.parse import parse_qs, urlencode, urlsplit
from uuid import UUID, uuid4

import psycopg

from .ad_requests import AdRequest
from .auth import AuthError, supabase_auth
from .chat_store import CHAT_LIMIT, RETENTION_SECONDS, ChatStore
from .instagram import STAGING_SECONDS, Instagram, InstagramError, to_jpeg
from .model_api import ModelAPI, ModelError
from .retention import run_retention

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
MIB = 1024 * 1024
SHOP_FIELDS = ("shop", "instagramId", "businessHours", "booking")
INSTAGRAM_AI_NOTICE = "이 게시글의 이미지는 AI로 생성되었으며, 실제 시술 결과와 다를 수 있습니다."
INSTAGRAM_CAPTION_LIMIT = 2200
FIELDS = (*SHOP_FIELDS, "prompt")
AD_REQUEST_RETENTION = 1800
AD_CANCEL_PATH = re.compile(r"/api/ads/requests/([^/]+)/cancel")
CHAT_PREFIX = "/api/ad-sessions/"
INSTAGRAM_SECTION = "/mypage.html?section=instagram"
INSTAGRAM_MEDIA = "/api/instagram/media/"
SIGNUP_PASSWORD_PATH = "/api/auth/signup/password"
SIGNUP_GRANT_TTL = 600
signup_grants = {}
signup_grants_lock = Lock()
ad_requests = {}
ad_requests_lock = Lock()


class ApiError(Exception):
    """웹 명세의 오류 응답을 구성합니다."""

    # 웹 API 오류 응답에 상태 코드와 재시도 정보를 보관합니다.
    def __init__(self, code, message, status=HTTPStatus.BAD_REQUEST, field=None, retry_after=None):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after
        self.body = {"code": code, "message": message}
        if field:
            self.body["field"] = field


# 화면과 저장소에서 같은 보관 정책을 사용합니다.
def chat_timestamps(updated):
    return {"updatedAt": round(updated * 1000), "expiresAt": round((updated + RETENTION_SECONDS) * 1000)}


# 수정 버전을 구별할 수 있는 간단한 예시 PNG를 만듭니다.
def sample_png(kind, version):
    width, height = 360, 360
    tint = 220 + version % 18
    background = bytes((tint, 218, 235))
    accent = bytes((129, 105, 161))
    rows = []
    for y in range(height):
        stripe = (y // 25) % 2 == 0 if kind == "price_table" else 105 < y < 255
        row = background * 110 + accent * 140 + background * 110 if stripe else background * width
        rows.append(b"\x00" + row)
    chunks = [(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)),
              (b"IDAT", zlib.compress(b"".join(rows))), (b"IEND", b"")]
    return b"\x89PNG\r\n\x1a\n" + b"".join(
        struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
        for tag, data in chunks
    )


# 서버에 저장한 결과 이미지에 식별자와 다운로드 경로를 부여합니다.
def create_image(store, session_id, kind, content):
    image_id = uuid4().hex
    store.save_image(image_id, session_id, kind, content)
    return {"image_id": image_id, "type": kind, "image_url": f"/api/images/{image_id}"}


# 서비스의 예약 URL과 필수 텍스트 필드를 검증합니다.
def validate_fields(fields):
    for name in FIELDS:
        if not fields.get(name):
            raise ApiError("INVALID_INPUT", "필수 입력값을 입력해 주세요.", field=name)
    if len(fields["prompt"]) > 200:
        raise ApiError("INVALID_INPUT", "프롬프트는 200자까지 입력할 수 있습니다.", field="prompt")
    if fields["instagramId"].startswith("@"):
        raise ApiError("INVALID_INPUT", "@를 빼고 계정명을 입력해 주세요.", field="instagramId")
    if not re.match(r"^https?://[^\s/?#]+", fields["booking"], re.IGNORECASE):
        raise ApiError("INVALID_INPUT", "올바른 예약 링크를 입력해 주세요.", field="booking")


# 업로드 파일이 요청 형식과 크기 제한에 맞는지 검증합니다.
def validate_photo(files):
    if len(files) != 1:
        raise ApiError("PHOTO_COUNT", "사진을 한 장만 첨부해 주세요.", field="images")
    image = files[0]
    data = image.get_payload(decode=True)
    if len(data) > 10 * MIB:
        raise ApiError("FILE_TOO_LARGE", "10 MiB 이하의 사진을 선택해 주세요.", field="images")
    png = image.get_content_type() == "image/png" and data.startswith(b"\x89PNG\r\n\x1a\n")
    jpeg = image.get_content_type() == "image/jpeg" and data.startswith(b"\xff\xd8\xff")
    if not (png or jpeg):
        raise ApiError("INVALID_INPUT", "JPG 또는 PNG 사진을 선택해 주세요.", field="images")


class WebHandler(SimpleHTTPRequestHandler):
    """정적 화면과 광고 작업 API를 처리합니다."""

    model = None

    # 서비스 프런트엔드 디렉터리만 정적 파일로 제공합니다.
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(FRONTEND), **kwargs)

    # HTTP 응답을 보내고 필요한 인증 쿠키와 재시도 헤더를 설정합니다.
    def reply(self, status, body=b"", content_type="application/json", filename=None, retry_after=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for cookie in getattr(self, "auth_cookies", ()):
            self.send_header("Set-Cookie", cookie)
        if retry_after is not None:
            self.send_header("Retry-After", str(retry_after))
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(body)

    # 공급자가 발급한 토큰만 브라우저의 HttpOnly 쿠키에 보관합니다.
    def set_auth_session(self, session):
        secure = "; Secure" if os.environ.get("ONECUT_SECURE_COOKIES") == "1" else ""
        self.auth_cookies = [
            f"{name}={session[key] if session else ''}; Path=/; HttpOnly; SameSite=Strict; Max-Age={age}{secure}"
            for name, key, age in (
                ("onecut_access", "access_token", int(session["expires_in"]) if session else 0),
                ("onecut_refresh", "refresh_token", 30 * 24 * 60 * 60 if session else 0),
            )
        ]

    # 토큰을 검증하고 만료되면 Supabase 세션을 갱신합니다.
    def browser_owner(self):
        if getattr(self, "auth_owner", None):
            return self.auth_owner
        cookies = SimpleCookie(self.headers.get("Cookie", ""))
        access = cookies.get("onecut_access")
        refresh = cookies.get("onecut_refresh")
        user = None
        if access:
            try:
                user = supabase_auth("user", access_token=access.value)
                self.auth_access_token = access.value
            except AuthError as error:
                if error.status != HTTPStatus.UNAUTHORIZED:
                    raise
        if user is None and refresh:
            session = supabase_auth("token?grant_type=refresh_token", {"refresh_token": refresh.value})
            self.set_auth_session(session)
            self.auth_access_token = session["access_token"]
            user = session["user"]
        if not user:
            raise AuthError(HTTPStatus.UNAUTHORIZED, "로그인이 필요합니다.")
        self.auth_owner = f'auth:{UUID(user["id"])}'
        return self.auth_owner

    # 이 브라우저의 Supabase 세션을 종료한 뒤 두 인증 쿠키를 만료시킵니다.
    def logout(self):
        try:
            self.browser_owner()
            supabase_auth("logout?scope=local", {}, access_token=self.auth_access_token)
        except AuthError as error:
            if error.status != HTTPStatus.UNAUTHORIZED:
                raise
        self.set_auth_session(None)

    # 인증 요청의 이메일을 공통 형식으로 검사합니다.
    def auth_data(self):
        data = self.read_json()
        email = data.get("email")
        if not isinstance(email, str) or len(email) > 254 or not re.fullmatch(r"[^@\s]+@[^@\s]+", email):
            raise ApiError("INVALID_EMAIL", "이메일 주소를 확인해 주세요.")
        return email, data

    # 가입과 로그인의 비밀번호 입력을 같은 방식으로 검사합니다.
    def auth_credentials(self):
        email, data = self.auth_data()
        password = data.get("password")
        if not isinstance(password, str) or not password or len(password.encode()) > 72:
            raise ApiError("INVALID_PASSWORD", "비밀번호를 확인해 주세요.")
        return {"email": email, "password": password}

    # 신규 가입은 이메일 인증을 완료해야 웹 세션을 발급합니다.
    def signup(self):
        email, _ = self.auth_data()
        if supabase_auth("signup", {"email": email, "password": token_urlsafe(32)}).get("access_token"):
            raise ApiError("EMAIL_CONFIRMATION_DISABLED", "이메일 가입 인증 설정을 확인해 주세요.",
                           HTTPStatus.SERVICE_UNAVAILABLE)

    # 비밀번호 로그인 결과를 브라우저 세션에 반영합니다.
    def login(self):
        self.set_auth_session(supabase_auth("token?grant_type=password", self.auth_credentials()))

    # 가입 확인 코드만 다시 요청합니다.
    def resend_signup_code(self):
        email, _ = self.auth_data()
        supabase_auth("resend", {"email": email, "type": "signup"})

    # 이메일을 확인하고 비밀번호 설정에만 사용할 일회성 권한을 보관합니다.
    def verify_signup_code(self):
        email, data = self.auth_data()
        code = data.get("code")
        if not isinstance(code, str) or not re.fullmatch(r"[0-9]{6,10}", code):
            raise ApiError("INVALID_CODE", "이메일로 받은 인증 코드를 입력해 주세요.")
        session = supabase_auth("verify", {"email": email, "token": code, "type": "email"})
        grant = token_urlsafe(32)
        now = time()
        with signup_grants_lock:
            for expired in [key for key, (deadline, _) in signup_grants.items() if deadline <= now]:
                del signup_grants[expired]
            signup_grants[grant] = (now + SIGNUP_GRANT_TTL, session)
        self.signup_grant_cookie(grant, SIGNUP_GRANT_TTL)

    # 가입 권한은 비밀번호 설정 경로에서만 사용합니다.
    def signup_grant_cookie(self, grant, age):
        secure = "; Secure" if os.environ.get("ONECUT_SECURE_COOKIES") == "1" else ""
        self.auth_cookies = [*getattr(self, "auth_cookies", ()),
                             f"onecut_signup={grant}; Path={SIGNUP_PASSWORD_PATH}; HttpOnly; "
                             f"SameSite=Strict; Max-Age={age}{secure}"]

    # 확인한 이메일의 비밀번호를 저장한 후에만 일반 세션을 발급합니다.
    def complete_signup(self):
        password = self.read_json().get("password")
        if not isinstance(password, str) or len(password) < 8 or len(password.encode()) > 72:
            raise ApiError("INVALID_PASSWORD", "비밀번호는 8자 이상, UTF-8 기준 72바이트 이하여야 합니다.")
        cookie = SimpleCookie(self.headers.get("Cookie", "")).get("onecut_signup")
        key = cookie.value if cookie else ""
        with signup_grants_lock:
            grant = signup_grants.pop(key, None)
        if not grant or grant[0] <= time():
            raise ApiError("SIGNUP_EXPIRED", "가입 인증이 만료됐습니다. 처음부터 다시 진행해 주세요.",
                           HTTPStatus.UNAUTHORIZED)
        deadline, session = grant
        try:
            supabase_auth("user", {"password": password}, access_token=session["access_token"], method="PUT")
        except AuthError:
            with signup_grants_lock:
                signup_grants[key] = (deadline, session)
            raise
        self.set_auth_session(session)
        self.signup_grant_cookie("", 0)

    # 인증 경로의 성공과 오류 응답 형식을 통일합니다.
    def run_auth(self, action):
        try:
            action()
            self.reply(HTTPStatus.NO_CONTENT)
        except AuthError as error:
            self.reply_error(ApiError("AUTH_ERROR", str(error), error.status))
        except ApiError as error:
            self.reply_error(error)

    # 현재 브라우저에 속한 작업만 조회합니다.
    def session(self, session_id, *, lock=False, include_photo=False):
        session = self.store.chat(session_id, lock=lock, include_photo=include_photo) if isinstance(session_id, str) else None
        if not session or session["owner"] != self.browser_owner():
            raise ApiError("NOT_FOUND", "작업을 찾을 수 없습니다. 이미지를 다시 생성해 주세요.", HTTPStatus.NOT_FOUND)
        return session

    # 서비스 오류를 공통 JSON 형식으로 반환합니다.
    def reply_error(self, error):
        self.reply(error.status, json.dumps({"error": error.body}, ensure_ascii=False).encode(), retry_after=error.retry_after)

    # 요청 본문을 읽기 전에 허용 크기를 확인합니다.
    def read_body(self, limit):
        length = self.headers.get("Content-Length", "")
        if not length.isdecimal() or len(length) > 12:
            raise ApiError("INVALID_FORM", "요청 본문을 확인해 주세요.")
        if int(length) > limit:
            self.close_connection = True
            raise ApiError("BODY_TOO_LARGE", "요청 크기가 너무 큽니다.", HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
        return self.rfile.read(int(length))

    # JSON 객체만 허용합니다.
    def read_json(self):
        if self.headers.get_content_type() != "application/json":
            raise ApiError("INVALID_FORM", "JSON 요청이 필요합니다.", HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
        try:
            data = json.loads(self.read_body(64 * 1024))
        except (UnicodeError, ValueError) as error:
            raise ApiError("INVALID_FORM", "요청 본문을 확인해 주세요.") from error
        if not isinstance(data, dict):
            raise ApiError("INVALID_FORM", "요청 본문을 확인해 주세요.")
        return data

    # 멀티파트 요청의 필드와 사진을 읽습니다.
    def read_multipart(self):
        if self.headers.get_content_type() != "multipart/form-data":
            raise ApiError("INVALID_FORM", "폼 요청이 필요합니다.", HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
        content_type = self.headers["Content-Type"]
        message = BytesParser(policy=policy.default).parsebytes(
            f"Content-Type: {content_type}\r\n\r\n".encode() + self.read_body(11 * MIB)
        )
        if not message.is_multipart():
            raise ApiError("INVALID_FORM", "폼 요청을 확인해 주세요.")
        return message.iter_parts()

    # 생성 요청의 입력과 서버 저장용 채팅 ID를 구분합니다.
    def generation_inputs(self):
        fields, files = {}, []
        for part in self.read_multipart():
            name = part.get_param("name", header="content-disposition")
            if name in (*FIELDS, "session_id", "request_id") and not part.get_filename():
                fields[name] = part.get_payload(decode=True).decode("utf-8", errors="replace").strip()
            elif name == "images" and part.get_filename():
                files.append(part)
        validate_fields(fields)
        validate_photo(files)
        return fields, files[0]

    # 채팅 잠금 안에서 최초 생성의 성공 여부를 확인합니다.
    def generate(self, inputs=None):
        fields, photo = inputs if inputs is not None else self.generation_inputs()
        session_id = fields.pop("session_id", uuid4().hex)
        current = self.ensure_chat(session_id)
        if current and current["result"]:
            return {**json.loads(current["result"]), "reused": True}
        if self.model is None:
            self.mock_error()
        draft = json.loads(current["draft"]) if current else {}
        draft["fields"] = fields
        draft["submittedFields"] = fields
        self.store.save(session_id, self.browser_owner(), draft, self.photo_record(photo))
        result_id = uuid4().hex
        images = self.call_ad_model(self.model.generate, fields, photo.get_payload(decode=True), photo.get_content_type(), generate=True) if self.model else [
            (kind, sample_png(kind, index))
            for index, kind in enumerate(("price_table", "nail_tip", "nail_tip"))
        ]
        results = [create_image(self.store, session_id, kind, content) for kind, content in images]
        result = {"session_id": session_id, "result_id": result_id, "results": results}
        self.store.result(session_id, fields, result, current["edits"] if current else 0)
        return result

    # 브라우저별 채팅 한도와 채팅 ID를 확인합니다.
    def ensure_chat(self, chat_id):
        if not re.fullmatch(r"[a-f0-9-]{32,36}", chat_id):
            raise ApiError("INVALID_INPUT", "채팅 ID를 확인해 주세요.", field="session_id")
        self.store.lock_chat(chat_id)
        current = self.store.chat(chat_id, lock=True, include_expired=True)
        if current:
            if current["owner"] != self.browser_owner() or current["updated"] + RETENTION_SECONDS <= time():
                raise ApiError("NOT_FOUND", "작업을 찾을 수 없습니다.", HTTPStatus.NOT_FOUND)
            return current
        if len(self.store.list(self.browser_owner())) >= CHAT_LIMIT:
            raise ApiError("SESSION_LIMIT_REACHED", "저장된 채팅을 삭제한 뒤 다시 시도해 주세요.", HTTPStatus.CONFLICT)
        return None

    # 첨부 파일과 표시 이름을 보관합니다.
    def photo_record(self, part):
        return part.get_payload(decode=True), part.get_filename(), part.get_content_type()

    # 편집한 매장 정보는 채팅 초안에 보관하고 최초 프롬프트는 기존 값에서 가져옵니다.
    def save_submitted_fields(self, draft, current):
        previous = json.loads(current["draft"]) if current else {}
        submitted = draft.get("submittedFields")
        if submitted is None:
            submitted = previous.get("submittedFields")
        if submitted is None:
            draft.pop("submittedFields", None)
            return
        if not isinstance(submitted, dict) or not all(isinstance(submitted.get(name), str) for name in SHOP_FIELDS):
            raise ApiError("INVALID_INPUT", "매장 정보를 확인해 주세요.", field="submittedFields")
        original = previous.get("submittedFields") or (json.loads(current["fields"]) if current and current["fields"] else {})
        prompt = original.get("prompt", draft["fields"].get("prompt"))
        if not isinstance(prompt, str):
            raise ApiError("INVALID_INPUT", "최초 프롬프트를 확인해 주세요.", field="prompt")
        fields = {name: submitted[name].strip() for name in SHOP_FIELDS}
        fields["prompt"] = prompt.strip()
        validate_fields(fields)
        draft["submittedFields"] = fields
        for key in ("publishDraft", "caption"):
            if key in previous:
                draft.setdefault(key, previous[key])

    # 채팅 초안을 저장하되 결과 버전은 생성 및 수정 경로에서만 갱신합니다.
    def save_draft(self, chat_id):
        current = self.ensure_chat(chat_id)
        parts = {part.get_param("name", header="content-disposition"): part for part in self.read_multipart()}
        try:
            draft = json.loads(parts["draft"].get_payload(decode=True))
            if not isinstance(draft, dict) or not isinstance(draft.get("fields"), dict):
                raise ValueError
        except (KeyError, ValueError) as error:
            raise ApiError("INVALID_INPUT", "채팅 초안을 확인해 주세요.") from error
        draft.pop("title", None)
        previous = json.loads(current["draft"]) if current else {}
        if "title" in previous:
            draft["title"] = previous["title"]
        self.save_submitted_fields(draft, current)
        photo = parts.get("photo")
        if photo:
            validate_photo([photo])
        keep_photo = draft.pop("keepPhoto", False) is True and photo is None
        self.store.save(chat_id, self.browser_owner(), draft, self.photo_record(photo) if photo else None,
                        keep_photo=keep_photo)
        return self.chat_payload(self.session(chat_id))

    # 저장된 초안과 현재 이미지 버전으로 화면 조회 응답을 만듭니다.
    def chat_payload(self, row):
        draft = json.loads(row["draft"])
        result = json.loads(row["result"]) if row["result"] else None
        if result and "submittedFields" not in draft and row["fields"]:
            draft["submittedFields"] = json.loads(row["fields"])
        return {**draft, "id": row["id"], **chat_timestamps(row["updated"]),
                "apiResults": result, "hasResults": bool(result), "editCount": row["edits"],
                "photoName": row["photo_name"], "photoType": row["photo_type"]}

    # 채팅 목록에는 별도 제목과 매장 정보를 함께 제공합니다.
    def chat_summary(self, row):
        draft = json.loads(row["draft"])
        return {"id": row["id"], "title": draft.get("title", ""),
                "fields": draft.get("submittedFields") or draft.get("fields", {}),
                **chat_timestamps(row["updated"])}

    # 저장된 초안을 목록용으로 요약합니다.
    def chat_summaries(self, include_policy=False):
        chats = [self.chat_summary(row) for row in self.store.list(self.browser_owner())]
        if include_policy:
            return {"chats": chats, "chatLimit": CHAT_LIMIT, "retentionSeconds": RETENTION_SECONDS}
        return chats

    # 요청 한 건의 로컬 오류 상태를 재현합니다.
    def mock_error(self):
        mode = self.headers.get("X-Onecut-Example")
        if mode == "queue":
            raise ApiError("QUEUE_FULL", "처리 중인 요청이 많습니다. 잠시 후 다시 시도해 주세요.",
                           HTTPStatus.TOO_MANY_REQUESTS, retry_after=10)
        if mode == "timeout":
            raise ApiError("GENERATION_TIMEOUT", "요청 시간이 초과됐습니다. 다시 시도해 주세요.",
                           HTTPStatus.GATEWAY_TIMEOUT)

    # 공통 지시와 개별 지시를 독립적으로 검증합니다.
    def edit_prompt(self, value, field):
        if not isinstance(value, str) or len(value.strip()) > 200:
            raise ApiError("INVALID_INPUT", "수정 프롬프트는 각각 200자까지 입력할 수 있습니다.", field=field)
        return value.strip()

    # 기존 한 장 수정 요청과 여러 장 수정 요청을 처리합니다.
    def edit(self, data=None):
        if data is None:
            data = self.read_json()
        if self.model is None:
            self.mock_error()
        if "images" in data:
            return self.edit_batch(data)

        image_id = data.get("image_id")
        image = self.store.image(image_id) if isinstance(image_id, str) else None
        if not image:
            raise ApiError("INVALID_INPUT", "수정할 네일팁 이미지를 선택해 주세요.", field="image_id")
        result = self.edit_batch({
            "session_id": image["chat_id"],
            "images": [{"image_id": image_id, "image_prompt": data.get("prompt", "")}],
        })
        item = result.pop("results")[0]
        if "error" in item:
            error = item["error"]
            raise ApiError(error["code"], error["message"], status=error.get("status", HTTPStatus.BAD_REQUEST),
                           field=error.get("field"), retry_after=error.get("retry_after"))
        return {**result, "image": item["image"]}

    # 수정 대상과 이미지별 지시를 확인한 뒤 요청 순서대로 처리합니다.
    def edit_batch(self, data):
        session_id = data.get("session_id")
        session = self.session(session_id, lock=True)
        common_prompt = self.edit_prompt(data.get("common_prompt", ""), "common_prompt")
        items = data.get("images")
        if not isinstance(items, list) or not 1 <= len(items) <= 13:
            raise ApiError("INVALID_INPUT", "수정할 이미지를 1~13장 선택해 주세요.", field="images")
        targets = [self.edit_target(item, common_prompt) for item in items]
        if len({target[0] for target in targets}) != len(targets):
            raise ApiError("INVALID_INPUT", "같은 이미지를 중복 선택할 수 없습니다.", field="images")
        current = json.loads(session["result"]) if session["result"] else None
        if current is None:
            raise ApiError("INVALID_INPUT", "이미지를 생성한 뒤 수정해 주세요.")
        if session["edits"] >= 3:
            raise ApiError("EDIT_LIMIT_EXCEEDED", "채팅당 수정은 최대 3회까지 가능합니다.")
        version = session["edits"] + 1
        active_ids = {image["image_id"] for image in current["results"]}
        results = self.edit_items(session_id, targets, version, active_ids)
        if any("image" in item for item in results):
            replacements = {item["image_id"]: item["image"] for item in results if "image" in item}
            current.setdefault("initial_results", current["results"])
            slots = {image["image_id"]: index for index, image in enumerate(current["results"])}
            current.setdefault("edit_turns", []).append({
                "common_prompt": common_prompt,
                "items": [
                    {"index": slots[image_id], "prompt": prompt, "image": replacements.get(image_id)}
                    for image_id, _, prompt in targets
                    if image_id in slots
                ],
            })
            current["results"] = [replacements.get(image["image_id"], image) for image in current["results"]]
            self.store.result(session_id, json.loads(session["fields"]), current, version)
        return {"session_id": session_id, "result_id": current["result_id"], "results": results,
                "initial_results": current.get("initial_results"), "edit_turns": current.get("edit_turns", [])}

    # 이미지 ID와 프롬프트를 별도 값으로 유지합니다.
    def edit_target(self, item, common_prompt):
        if not isinstance(item, dict) or not isinstance(item.get("image_id"), str):
            raise ApiError("INVALID_INPUT", "수정할 이미지 ID를 입력해 주세요.", field="image_id")
        image_prompt = self.edit_prompt(item.get("image_prompt", ""), "image_prompt")
        if not common_prompt and not image_prompt:
            raise ApiError("INVALID_INPUT", "공통 또는 이미지별 수정 프롬프트를 입력해 주세요.", field="image_prompt")
        return item["image_id"], common_prompt, image_prompt

    # 대기열이 찬 경우 나머지 이미지도 사용자 재시도 대상으로 남깁니다.
    def edit_items(self, session_id, targets, version, active_ids):
        results, queue_error = [], None
        for target in targets:
            try:
                if queue_error:
                    raise queue_error
                image = self.edit_item(session_id, target, version, active_ids)
                results.append({"image_id": target[0], "image": image})
            except ApiError as error:
                results.append({"image_id": target[0], "error": error.body})
            except ModelError as error:
                if error.status == HTTPStatus.GATEWAY_TIMEOUT:
                    raise
                if error.status == HTTPStatus.TOO_MANY_REQUESTS:
                    queue_error = error
                body = ApiError(error.code, str(error), error.status, field=error.field).body
                body.update(status=error.status, retry_after=error.retry_after)
                results.append({"image_id": target[0], "error": body})
        return results

    # 가격표는 개별 지시만 보내고 네일팁은 공통 지시도 전달합니다.
    def edit_item(self, session_id, target, version, active_ids):
        image_id, common_prompt, image_prompt = target
        image = self.store.image(image_id) if image_id in active_ids else None
        if not image or image["chat_id"] != session_id or image["kind"] not in ("nail_tip", "price_table"):
            raise ApiError("INVALID_INPUT", "이 채팅에서 수정할 수 있는 이미지를 선택해 주세요.", field="image_id")
        kind = image["kind"]
        if kind == "price_table":
            if not image_prompt:
                raise ApiError("INVALID_INPUT", "가격표에는 이미지별 수정 프롬프트를 사용해 주세요.", field="image_prompt")
            common_prompt = ""
        content = self.call_ad_model(self.model.edit, image["content"], common_prompt, image_prompt) if self.model else sample_png(kind, 3 + version)
        return create_image(self.store, session_id, kind, content)

    # 게시 순서대로 현재 사용자의 채팅 이미지 종류와 원본을 반환합니다.
    def selected_post_images(self, session_id, image_ids):
        session = self.session(session_id)
        if not isinstance(image_ids, list) or not 1 <= len(image_ids) <= 13:
            raise ApiError("INVALID_INPUT", "게시할 이미지를 1~13장 선택해 주세요.", field="image_ids")
        if not all(isinstance(item, str) for item in image_ids):
            raise ApiError("INVALID_INPUT", "현재 작업에 속한 이미지만 선택해 주세요.", field="image_ids")
        if len(set(image_ids)) != len(image_ids):
            raise ApiError("INVALID_INPUT", "같은 이미지를 중복 선택할 수 없습니다.", field="image_ids")
        images = self.store.selected_images(session_id, image_ids)
        if len(images) != len(image_ids):
            raise ApiError("INVALID_INPUT", "현재 작업에 속한 이미지만 선택해 주세요.", field="image_ids")
        return session, [images[image_id] for image_id in image_ids]

    # 게시에 선택한 이미지 묶음의 문구 초안을 반환합니다.
    def copy(self):
        data = self.read_json()
        session, images = self.selected_post_images(data.get("session_id"), data.get("image_ids"))
        tips = [image["content"] for image in images if image["kind"] == "nail_tip"]
        if not 1 <= len(tips) <= 12:
            raise ApiError("INVALID_INPUT", "네일팁 이미지를 1~12장 선택해 주세요.", field="image_ids")
        draft = json.loads(session["draft"])
        fields = draft.get("submittedFields") or json.loads(session["fields"])
        if self.model:
            shop_fields = {name: fields[name] for name in SHOP_FIELDS}
            return self.model.copy(shop_fields, tips)
        caption = (f'{fields["shop"]} 이달의 아트\n인스타그램 @{fields["instagramId"]}\n'
                   f'영업시간 {fields["businessHours"]}\n예약 {fields["booking"]}')
        return {"caption": caption, "hashtags": "#이달의아트 #네일아트"}

    # 연결 상태에는 토큰을 포함하지 않습니다.
    def instagram_status(self):
        account = self.store.instagram_account(self.browser_owner())
        if not account:
            return {}
        return {"username": account["username"], "expired": not account["config_id"] or account["expires"] <= time()}

    # 콜백 요청의 상태는 서비스 로그인 계정 및 브라우저와 함께 검증합니다.
    def start_instagram(self):
        meta = Instagram.configured()
        state = token_urlsafe(32)
        encrypted = meta.cipher.encrypt(f"{self.browser_owner()}:{state}".encode()).decode()
        self.instagram_cookie(encrypted, STAGING_SECONDS)
        return {"url": meta.authorize(state)}

    # OAuth 상태 쿠키는 앱 내부의 연결 완료 요청에만 보냅니다.
    def instagram_cookie(self, value, age):
        self.auth_cookies = [*getattr(self, "auth_cookies", ()),
                             f"onecut_ig_state={value}; Path=/api/instagram/connect; HttpOnly; "
                             f"Secure; SameSite=Strict; Max-Age={age}"]

    # 교차 사이트 콜백을 받은 후 마이페이지에서 로그인 세션으로 연결을 완료합니다.
    def instagram_callback(self, target):
        self.requestline = f"GET {target.path} {self.request_version}"
        query = parse_qs(target.query)
        fragment = urlencode({name: query[name][0] for name in ("code", "state", "error") if name in query})
        self.send_response(HTTPStatus.SEE_OTHER)
        self.send_header("Location", f"{INSTAGRAM_SECTION}#{fragment or 'error=cancelled'}")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Length", "0")
        self.end_headers()

    # 사용자 세션과 OAuth 상태가 일치할 때에만 연결 정보를 저장합니다.
    def connect_instagram(self):
        meta = Instagram.configured()
        data = self.read_json()
        state, code = data.get("state"), data.get("code")
        cookie = SimpleCookie(self.headers.get("Cookie", "")).get("onecut_ig_state")
        self.instagram_cookie("", 0)
        if not cookie or not isinstance(state, str) or not isinstance(code, str) or not code:
            raise ApiError("INSTAGRAM_STATE", "인스타그램 연결을 다시 시작해 주세요.")
        owner = self.browser_owner()
        meta.state_owner(cookie.value, state, owner)
        account = meta.connect(code)
        self.store.save_instagram_account(owner, account["account_id"], account["username"], account["token"],
                                          time() + account["ttl"], account["business_id"], account["config_id"])
        return {"username": account["username"], "expired": False}

    # 로그인 사용자의 연결만 해제합니다.
    def disconnect_instagram(self):
        self.store.delete_instagram_account(self.browser_owner())

    # 인증이 필요 없는 임시 링크에서는 해당 JPEG만 내보냅니다.
    def serve_instagram_media(self, path):
        self.requestline = f"GET {INSTAGRAM_MEDIA}[temporary] {self.request_version}"
        token = path.removeprefix(INSTAGRAM_MEDIA)
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
            return self.send_error(HTTPStatus.NOT_FOUND)
        try:
            store = ChatStore(self.database_url, initialize=False)
            with store.db:
                row = store.instagram_media(token)
        except psycopg.OperationalError:
            return self.send_error(HTTPStatus.SERVICE_UNAVAILABLE)
        if not row:
            return self.send_error(HTTPStatus.NOT_FOUND)
        self.reply(HTTPStatus.OK, row["content"], "image/jpeg")

    # 같은 요청으로 이미 확인한 결과가 있거나 확인 대기일 때 중복 제출을 막습니다.
    def published_result(self, owner, request_id):
        previous = self.store.instagram_publication(owner, request_id)
        if previous is None:
            return None
        if not previous["media_id"]:
            raise ApiError("INSTAGRAM_PUBLISH_UNKNOWN", "게시 결과를 확인하지 못했습니다. 인스타그램에서 게시 여부를 확인해 주세요.",
                           HTTPStatus.CONFLICT)
        return {"media_id": previous["media_id"]}

    # 게시 요청의 문구, 요청 식별자, 이미지 소유권을 확인합니다.
    def publish_instagram(self):
        data = self.read_json()
        caption = data.get("caption")
        if not isinstance(caption, str) or not caption.strip():
            raise ApiError("INVALID_INPUT", "게시글 문구를 입력해 주세요.", field="caption")
        submitted_length = len(caption.strip())
        body = caption.replace(INSTAGRAM_AI_NOTICE, "").strip()
        caption = f"{INSTAGRAM_AI_NOTICE}\n\n{body}" if body else INSTAGRAM_AI_NOTICE
        if max(submitted_length, len(caption)) > INSTAGRAM_CAPTION_LIMIT:
            raise ApiError("INVALID_INPUT", f"게시글 문구를 {INSTAGRAM_CAPTION_LIMIT:,}자 이하로 줄여 주세요.",
                           field="caption")
        try:
            request_id = UUID(str(data.get("request_id")))
        except ValueError as error:
            raise ApiError("INVALID_INPUT", "게시 요청을 다시 시작해 주세요.", field="request_id") from error
        owner = self.browser_owner()
        previous = self.published_result(owner, request_id)
        if previous:
            return previous
        _, images = self.selected_post_images(data.get("session_id"), data.get("image_ids"))
        account = self.store.instagram_account(owner)
        if not account or not account["config_id"] or account["expires"] <= time():
            raise ApiError("INSTAGRAM_NOT_CONNECTED", "마이페이지에서 인스타그램 계정을 연결해 주세요.", HTTPStatus.CONFLICT)
        return self.send_instagram_post(owner, request_id, account, [image["content"] for image in images], caption)

    # Meta가 파일을 읽는 동안만 임시 주소를 제공하고 마지막 발행은 한 번만 요청합니다.
    def send_instagram_post(self, owner, request_id, account, images, caption):
        meta = Instagram.configured()
        token = meta.read_token(account["encrypted_token"])
        keys = [token_urlsafe(32) for _ in images]
        try:
            for key, image in zip(keys, images):
                self.store.stage_instagram_media(key, to_jpeg(image), time() + STAGING_SECONDS)
            urls = [f"{meta.origin}{INSTAGRAM_MEDIA}{key}" for key in keys]
            container = meta.create_container(account["account_id"], token, urls, caption)
            meta.ready(container, token)
            if not self.store.claim_instagram_publication(owner, request_id):
                result = self.published_result(owner, request_id)
                if result is None:
                    raise ApiError("INSTAGRAM_PUBLISH_UNKNOWN", "게시 결과를 확인해 주세요.", HTTPStatus.CONFLICT)
                return result
            try:
                media_id = meta.publish(account["account_id"], token, container)
            except InstagramError as error:
                raise ApiError("INSTAGRAM_PUBLISH_UNKNOWN",
                               "게시 결과를 확인하지 못했습니다. 인스타그램에서 게시 여부를 확인해 주세요.",
                               HTTPStatus.CONFLICT) from error
            self.store.save_instagram_publication(owner, request_id, media_id)
            return {"media_id": media_id}
        finally:
            self.store.delete_instagram_media(keys)

    # 요청마다 서버에서 발급한 호출 ID로 현재 실행 중인 장을 추적합니다.
    def call_ad_model(self, operation, *args, generate=False):
        job = getattr(self, "ad_request", None)
        if job is None:
            return operation(*args)
        with job.calling(generate=generate) as request_id:
            return operation(*args, request_id=request_id)

    # 대기 중인 시도까지 취소할 수 있도록 DB 쓰기 잠금보다 먼저 등록합니다.
    @contextmanager
    def track_ad_request(self, owner, request_id):
        request_id = self.parse_ad_request_id(request_id)
        job = AdRequest(self.model, owner, request_id)
        with ad_requests_lock:
            now = monotonic()
            for expired_id in [key for key, entry in ad_requests.items() if entry.expires is not None and entry.expires <= now]:
                del ad_requests[expired_id]
            if request_id in ad_requests:
                raise ApiError("REQUEST_IN_PROGRESS", "이미 사용한 요청 ID입니다.", HTTPStatus.CONFLICT)
            ad_requests[request_id] = job
        self.ad_request = job
        try:
            yield job
        finally:
            self.ad_request = None
            with ad_requests_lock:
                job.expires = monotonic() + AD_REQUEST_RETENTION

    # 소유 계정에 속한 시도만 중지하고 저장용 잠금을 사용하지 않습니다.
    def cancel_ad_request(self, request_id):
        try:
            owner = self.browser_owner()
        except AuthError as error:
            if error.status == HTTPStatus.UNAUTHORIZED:
                raise ApiError("UNAUTHORIZED", "로그인이 필요합니다.", error.status) from error
            raise
        with ad_requests_lock:
            job = ad_requests.get(self.parse_ad_request_id(request_id))
            if job is None or job.owner != owner or (job.expires is not None and job.expires <= monotonic()):
                raise ApiError("NOT_FOUND", "요청한 작업을 찾을 수 없습니다.", HTTPStatus.NOT_FOUND)
            if job.expires is None:
                job.cancel()

    # URL과 요청 본문에서 같은 광고 시도 ID를 사용합니다.
    def parse_ad_request_id(self, value):
        try:
            return str(UUID(value))
        except (AttributeError, TypeError, ValueError) as error:
            raise ApiError("INVALID_INPUT", "요청 ID 형식을 확인해 주세요.", field="request_id") from error

    # 인증한 요청마다 독립 DB 연결을 사용합니다.
    @contextmanager
    def request_store(self):
        owner = self.browser_owner()
        self.store = ChatStore(self.database_url, initialize=False)
        try:
            yield owner
        finally:
            self.store.db.close()

    # 모델 작업의 요청 본문을 검증하고 쓰기 트랜잭션을 실행합니다.
    def execute_api(self, action, owner, write, ad_inputs):
        if ad_inputs is None:
            with self.store.db.transaction() if write else nullcontext():
                if write:
                    self.store.lock_owner(owner)
                return action()
        inputs = ad_inputs()
        fields = inputs[0] if isinstance(inputs, tuple) else inputs
        # 업데이트 전 프런트에서 보낸 요청에도 서빙용 UUID를 발급합니다.
        request_id = fields.pop("request_id") if "request_id" in fields else str(uuid4())
        with self.track_ad_request(owner, request_id) as job:
            with self.store.db.transaction():
                self.store.lock_owner(owner)
                job.check()
                result = action(inputs)
                job.finish()
                return result

    # 쿠키를 검증하고 각 API 처리 결과를 HTTP 응답으로 변환합니다.
    def run_api(self, action, status=HTTPStatus.OK, *, write=False, ad_inputs=None, use_store=True):
        try:
            if use_store:
                with self.request_store() as owner:
                    result = self.execute_api(action, owner, write, ad_inputs)
            else:
                result = action()
            body = json.dumps(result, ensure_ascii=False).encode() if result is not None else b""
            self.reply(status, body)
        except ApiError as error:
            self.reply_error(error)
        except InstagramError as error:
            self.reply_error(ApiError(error.code, str(error), error.status))
        except ModelError as error:
            self.reply_error(ApiError(error.code, str(error), error.status, field=error.field,
                                      retry_after=error.retry_after))
        except AuthError as error:
            self.reply_error(ApiError("AUTH_ERROR", str(error), error.status))
        except psycopg.OperationalError:
            self.reply_error(ApiError("DATABASE_UNAVAILABLE", "저장소에 연결할 수 없습니다. 다시 시도해 주세요.",
                                      HTTPStatus.SERVICE_UNAVAILABLE))

    # 생성, 수정, 미리보기 문구 요청을 분기합니다.
    def do_POST(self):
        path = urlsplit(self.path).path
        auth_routes = {
            "/api/auth/signup": self.signup, "/api/auth/login": self.login,
            "/api/auth/resend": self.resend_signup_code, "/api/auth/verify": self.verify_signup_code,
            SIGNUP_PASSWORD_PATH: self.complete_signup,
            "/api/auth/logout": self.logout,
        }
        if path in auth_routes:
            return self.run_auth(auth_routes[path])
        instagram_routes = {
            "/api/instagram/authorize": self.start_instagram,
            "/api/instagram/connect": self.connect_instagram,
            "/api/instagram/publish": self.publish_instagram,
        }
        if path in instagram_routes:
            return self.run_api(instagram_routes[path], write=path == "/api/instagram/connect")
        self.run_ad(path)

    # 취소는 활성 시도의 메모리 상태만 확인하므로 쓰기 잠금과 독립적으로 응답합니다.
    def run_ad(self, path):
        if cancel := AD_CANCEL_PATH.fullmatch(path):
            return self.run_api(lambda: self.cancel_ad_request(cancel[1]), HTTPStatus.ACCEPTED, use_store=False)
        if path == "/api/ads/generate":
            return self.run_api(self.generate, ad_inputs=self.generation_inputs)
        if path == "/api/ads/edit":
            return self.run_api(self.edit, ad_inputs=self.read_json)
        if path == "/api/ads/preview/copy":
            return self.run_api(self.run_copy)
        return self.run_api(self.unknown_ad_route, use_store=False)

    # 미리보기 문구의 예시 오류를 실제 처리 전에 적용합니다.
    def run_copy(self):
        if self.model is None:
            self.mock_error()
        return self.copy()

    # 미등록 경로는 기존과 같이 세션 검증 후 404를 반환합니다.
    def unknown_ad_route(self):
        self.browser_owner()
        raise ApiError("NOT_FOUND", "요청 경로를 찾을 수 없습니다.", HTTPStatus.NOT_FOUND)

    # 채팅 초안 저장 요청을 처리합니다.
    def do_PUT(self):
        self.run_api(lambda: self.save_draft(self.path_chat_id()), write=True)

    # 소유한 채팅의 표시 제목만 변경합니다.
    def rename_chat(self, chat_id):
        row = self.session(chat_id, lock=True)
        title = self.read_json().get("title")
        title = title.strip() if isinstance(title, str) else ""
        if not 1 <= len(title) <= 60:
            raise ApiError("INVALID_INPUT", "채팅 제목은 1~60자로 입력해 주세요.", field="title")
        draft = json.loads(row["draft"])
        draft["title"] = title
        self.store.rename(chat_id, draft)
        return {"title": title}

    # 채팅 제목 변경 요청을 처리합니다.
    def do_PATCH(self):
        self.run_api(lambda: self.rename_chat(self.path_chat_id()), write=True)

    # 세션 URL에서 채팅 ID를 가져옵니다.
    def path_chat_id(self):
        path = urlsplit(self.path).path
        if not path.startswith(CHAT_PREFIX):
            raise ApiError("NOT_FOUND", "요청 경로를 찾을 수 없습니다.", HTTPStatus.NOT_FOUND)
        return path.removeprefix(CHAT_PREFIX)

    # 정적 화면과 저장된 채팅 및 이미지 요청을 처리합니다.
    def do_GET(self):
        target = urlsplit(self.path)
        path = target.path
        if path.startswith("/api/instagram"):
            return self.get_instagram(target)
        if path == "/api/auth/session":
            return self.run_auth(self.browser_owner)
        if path == CHAT_PREFIX.rstrip("/"):
            return self.run_api(lambda: self.chat_summaries("policy" in parse_qs(target.query).get("include", [])))
        if path.startswith(CHAT_PREFIX):
            if path.endswith("/photo"):
                return self.serve_file(path)
            return self.run_api(lambda: self.chat_payload(self.session(self.path_chat_id())))
        if path.startswith("/api/images/"):
            return self.serve_file(path)
        return super().do_GET()

    # 인스타그램 연결 상태, 콜백, 게시 이미지 요청을 분기합니다.
    def get_instagram(self, target):
        if target.path == "/api/instagram/callback":
            return self.instagram_callback(target)
        if target.path == "/api/instagram":
            return self.run_api(self.instagram_status)
        if target.path.startswith(INSTAGRAM_MEDIA):
            return self.serve_instagram_media(target.path)
        return self.send_error(HTTPStatus.NOT_FOUND)

    # 조회한 파일만 응답하며, 만료 삭제는 예약 작업에 맡깁니다.
    def serve_file(self, path):
        try:
            with self.request_store():
                content, mime, filename = self.load_file(path)
            self.reply(HTTPStatus.OK, content, mime, filename)
        except ApiError as error:
            self.reply_error(error)
        except AuthError as error:
            self.reply_error(ApiError("AUTH_ERROR", str(error), error.status))
        except psycopg.OperationalError:
            self.reply_error(ApiError("DATABASE_UNAVAILABLE", "저장소에 연결할 수 없습니다. 다시 시도해 주세요.",
                                      HTTPStatus.SERVICE_UNAVAILABLE))

    # 소유 계정과 유효기간을 확인한 뒤 서버에 저장된 파일을 읽습니다.
    def load_file(self, path):
        if path.startswith(CHAT_PREFIX):
            row = self.session(self.path_chat_id().removesuffix("/photo"), include_photo=True)
            if row["photo"] is None:
                raise ApiError("NOT_FOUND", "첨부 사진을 찾을 수 없습니다.", HTTPStatus.NOT_FOUND)
            return row["photo"], row["photo_type"], None
        image_id = path.removeprefix("/api/images/")
        image = self.store.image(image_id)
        if not image:
            raise ApiError("NOT_FOUND", "이미지를 찾을 수 없습니다.", HTTPStatus.NOT_FOUND)
        self.session(image["chat_id"])
        stamp = datetime.now().strftime("%Y-%m-%d-%H-%M-%S")
        return image["content"], "image/png", f"{stamp}_{image_id}.png"

    # 채팅과 모든 이미지 버전을 한 트랜잭션에서 삭제합니다.
    def do_DELETE(self):
        if urlsplit(self.path).path == "/api/instagram":
            return self.run_api(self.disconnect_instagram, HTTPStatus.NO_CONTENT, write=True)
        self.run_api(self.delete_session, HTTPStatus.NO_CONTENT, write=True)

    # 삭제 전에 브라우저 소유권을 확인합니다.
    def delete_session(self):
        chat_id = self.path_chat_id()
        self.session(chat_id)
        self.store.delete(chat_id)


# 웹 개발 서버를 로컬 인터페이스에서 실행합니다.
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8507)
    args = parser.parse_args()
    database_url = os.environ.get("SUPABASE_DB_URL")
    if not database_url:
        parser.exit(2, "SUPABASE_DB_URL 환경 변수를 설정해 주세요.\n")
    model_url = os.environ.get("AI_BASE_URL", "").strip()
    if model_url:
        model_address = urlsplit(model_url)
        if model_address.scheme not in ("http", "https") or not model_address.hostname:
            parser.exit(2, "AI_BASE_URL에 모델 서버의 HTTP(S) 주소를 입력해 주세요.\n")
        WebHandler.model = ModelAPI(model_url)
    try:
        ChatStore(database_url).db.close()
        WebHandler.database_url = database_url
    except psycopg.Error:
        parser.exit(1, "Postgres 접속 정보와 스키마 생성 권한을 확인해 주세요.\n")
    stop = Event()
    worker = Thread(target=run_retention, args=(database_url, stop), name="chat-retention", daemon=True)
    try:
        with ThreadingHTTPServer(("127.0.0.1", args.port), WebHandler) as server:
            worker.start()
            server.serve_forever()
    finally:
        stop.set()


if __name__ == "__main__":
    main()
