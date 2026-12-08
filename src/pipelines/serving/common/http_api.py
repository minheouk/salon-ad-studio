"""목업과 실제 서빙 API가 같이 쓰는 HTTP 처리.

요청을 읽어 검사하고, 처리 결과와 오류를 API 명세의 형식으로 돌려준다.
받은 사진과 요청 내용은 메모리에서만 쓰고 디스크에 저장하지 않는다.
"""

import json
import re
import time
from email import policy
from email.parser import BytesParser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

from src.pipelines.serving.common.generation import (
    COPY,
    EDIT,
    IMAGES,
    RESULT_TTL_SECONDS,
    Generation,
    Generator,
    Job,
)
from src.pipelines.serving.common.signed_url import check_signed_url, signed_url
from src.pipelines.serving.common.validation import (
    MAX_COPY_IMAGES,
    MAX_FILE_BYTES,
    MAX_PHOTOS,
    ApiError,
    check_copy_images,
    check_edit_instructions,
    check_photos,
    check_prompt,
    check_request_id,
)

# 외부에 포트를 열지 않는다. VM에서는 SSH 포트 전달로만 접속한다.
HOST = "127.0.0.1"
# 주소 -> 생성 종류.
# /generate: 네일 팁 세트 사진 1장으로 이미지를 만든다.
# /edit: 결과 수정 단계. 이미지 1장을 받아 수정본 1장을 만든다. 문구는 만들지 않는다.
# /copy: 이미지를 다 고른 뒤 게시 미리보기에서 따로 부른다. 최종 이미지 여러 장으로 문구를 만든다.
GENERATE_ROUTES = {"/generate": IMAGES, "/edit": EDIT, "/copy": COPY}
# 파일로 받는 요청 필드. /generate·/copy는 images, /edit은 수정할 이미지 1장을 image로 받는다.
FILE_FIELD = {IMAGES: "images", EDIT: "image", COPY: "images"}
# 이미지 최대 장수 × 최대 크기에, 텍스트 필드와 multipart 경계 문자열 몫으로 1MB를 더한다.
# /copy 한도는 장수·용량이 정해지지 않아 임시 값이다.
EXTRA_BODY_BYTES = 1024 * 1024
MAX_BODY_BYTES = {
    IMAGES: MAX_PHOTOS * MAX_FILE_BYTES + EXTRA_BODY_BYTES,
    EDIT: MAX_PHOTOS * MAX_FILE_BYTES + EXTRA_BODY_BYTES,
    COPY: MAX_COPY_IMAGES * MAX_FILE_BYTES + EXTRA_BODY_BYTES,
}
RESULT_PATH = re.compile(r"/api/results/([0-9a-f]{32})/([0-9]+)")
# AI-04: 웹 타임아웃 때 보내는 중지 요청. 요청 본문은 없다.
CANCEL_PATH = re.compile(r"/requests/([^/]+)/cancel")
# requestId를 받는 생성 종류. /copy는 중지 대상이 아니라 받지 않는다.
CANCELLABLE = {IMAGES, EDIT}


def parse_form(content_type: str, body: bytes) -> tuple[dict[str, str], dict[str, list[bytes]]]:
    """multipart/form-data 본문을 텍스트 필드와 파일 필드(images, image)로 나눈다.

    파일은 같은 이름이 여러 번 올 수 있어서(images) 보낸 순서대로 목록에 모은다. 텍스트는 마지막 값을 쓴다.
    """
    message = BytesParser(policy=policy.HTTP).parsebytes(
        f"Content-Type: {content_type}\r\n\r\n".encode() + body
    )
    fields: dict[str, str] = {}
    files: dict[str, list[bytes]] = {}
    for part in message.iter_parts():
        name = part.get_param("name", header="content-disposition")
        data = part.get_payload(decode=True) or b""
        if name in FILE_FIELD.values():
            files.setdefault(name, []).append(data)
        elif name:
            fields[name] = data.decode("utf-8", errors="replace")
    return fields, files


def check_generate_input(fields: dict[str, str], files: dict[str, list[bytes]]) -> None:
    check_photos(files.get("images", []))
    check_prompt(fields.get("prompt"))


def check_edit_input(fields: dict[str, str], files: dict[str, list[bytes]]) -> None:
    # 수정할 이미지 1장(image)과, 공통 프롬프트(commonPrompt)·개별 프롬프트(imagePrompt) 중 하나 이상을 받는다.
    check_photos(files.get("image", []), field="image")
    check_edit_instructions(fields.get("commonPrompt"), fields.get("imagePrompt"))


def check_copy_input(fields: dict[str, str], files: dict[str, list[bytes]]) -> None:
    # 게시할 최종 이미지와 매장 정보만 받는다. 프롬프트는 받지 않으므로 검사하지 않는다.
    check_copy_images(files.get("images", []))


INPUT_CHECKS = {IMAGES: check_generate_input, EDIT: check_edit_input, COPY: check_copy_input}


def ms_between(start: float, end: float) -> int:
    return round((end - start) * 1000)


def generation_view(done: Generation) -> dict:
    timing = {
        "wait": ms_between(done.received_at, done.started_at),
        "run": ms_between(done.started_at, done.finished_at),
        "total": ms_between(done.received_at, done.finished_at),
    }
    if done.output.copy is not None:
        return {"timing_ms": timing, **done.output.copy}
    expires_in = round(done.finished_wall_time + RESULT_TTL_SECONDS - time.time())
    if done.kind == EDIT:
        # 수정본은 1장이라 목록 대신 result 하나로 준다. 종류(type)는 보낸 쪽이 알고 있어서 넣지 않는다.
        return {
            "generation_id": done.id,
            "timing_ms": timing,
            "result": {"url": signed_url(f"/api/results/{done.id}/1")},
            "results_expire_in_seconds": expires_in,
        }
    return {
        "generation_id": done.id,
        "timing_ms": timing,
        "results": [
            {"type": result["type"], "url": signed_url(f"/api/results/{done.id}/{number}")}
            for number, result in enumerate(done.output.results, start=1)
        ],
        "results_expire_in_seconds": expires_in,
    }


class ApiHandler(BaseHTTPRequestHandler):
    generator: Generator
    # /generate·/edit에 requestId를 꼭 받을지. 웹 백엔드가 requestId를 보내는 버전을 배포했다고 알려 오면 켠다.
    require_request_id = False

    def do_POST(self) -> None:
        try:
            path = urlsplit(self.path).path
            cancel = CANCEL_PATH.fullmatch(path)
            if cancel:
                self.send_json(HTTPStatus.OK, self.cancel(unquote(cancel[1])))
                return
            kind = GENERATE_ROUTES.get(path)
            if kind is None:
                raise ApiError("NOT_FOUND", "없는 주소입니다.", 404)
            self.send_json(HTTPStatus.OK, generation_view(self.generate(kind)))
        except ApiError as error:
            self.send_error_json(error)

    def cancel(self, request_id: str) -> dict:
        # 본문은 쓰지 않는다. 혹시 보냈다면 읽지 않은 데이터가 다음 요청에 섞이지 않게 연결을 닫는다.
        if int(self.headers.get("Content-Length") or 0):
            self.close_connection = True
        check_request_id(request_id, required=True)
        return {"requestId": request_id, "status": self.generator.cancel(request_id)}

    def do_GET(self) -> None:
        try:
            url = urlsplit(self.path)
            match = RESULT_PATH.fullmatch(url.path)
            if not match:
                raise ApiError("NOT_FOUND", "없는 주소입니다.", 404)
            check_signed_url(url.path, parse_qs(url.query))
            self.send_png(self.generator.result_png(match[1], int(match[2])))
        except ApiError as error:
            self.send_error_json(error)

    def generate(self, kind: str) -> Generation:
        fields, files = self.read_form(MAX_BODY_BYTES[kind])
        # 처리 시간은 요청 본문을 다 받은 뒤부터 잰다. 업로드 시간은 넣지 않는다.
        received_at = time.monotonic()
        request_id = None
        if kind in CANCELLABLE:
            request_id = check_request_id(fields.get("requestId"), self.require_request_id)
        # 매장 정보 형식 검사는 웹 백엔드가 한다. 서빙은 받은 값을 그대로 쓴다.
        INPUT_CHECKS[kind](fields, files)
        return self.generator.generate(Job(kind, fields, files[FILE_FIELD[kind]], received_at, request_id))

    def read_form(self, max_body_bytes: int) -> tuple[dict[str, str], dict[str, list[bytes]]]:
        length = int(self.headers.get("Content-Length") or 0)
        if length > max_body_bytes:
            # 본문을 읽지 않고 거절하므로 연결을 닫아 남은 데이터가 다음 요청으로 섞이지 않게 한다.
            self.close_connection = True
            raise ApiError(
                "BODY_TOO_LARGE", "요청 크기가 너무 큽니다. 용량이 더 작은 사진으로 다시 시도해 주세요.", 413
            )
        content_type = self.headers.get("Content-Type", "")
        if self.headers.get_content_type() != "multipart/form-data":
            raise ApiError(
                "INVALID_FORM", "요청 형식이 올바르지 않습니다. multipart/form-data로 보내 주세요.", 415
            )
        return parse_form(content_type, self.rfile.read(length))

    def send_error_json(self, error: ApiError) -> None:
        headers = {}
        if error.retry_after is not None:
            headers["Retry-After"] = str(error.retry_after)
        payload = {"error": {"code": error.code, "field": error.field, "message": error.message}}
        self.send_json(error.status, payload, headers)

    def send_json(self, status: int, payload: dict, headers: dict | None = None) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_body(status, "application/json; charset=utf-8", body, headers or {})

    def send_png(self, png: bytes) -> None:
        self.send_body(HTTPStatus.OK, "image/png", png, {})

    def send_body(self, status: int, content_type: str, body: bytes, headers: dict) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)


def serve(generator: Generator, port: int, name: str, require_request_id: bool = False) -> None:
    ApiHandler.generator = generator
    ApiHandler.require_request_id = require_request_id
    server = ThreadingHTTPServer((HOST, port), ApiHandler)
    print(f"{name}: http://{HOST}:{port}  (종료: Ctrl+C)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()
