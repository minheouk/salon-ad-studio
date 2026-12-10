"""목업과 실제 서빙 API가 같이 쓰는 생성 처리.

- 요청 하나를 받으면 끝날 때까지 기다렸다가 결과를 돌려준다 (동기 방식).
- 이미지 생성, 수정, 문구는 줄을 나눈다. 줄마다 한 번에 하나씩 처리하고, 가득 차면 새 요청을 거절한다.
- 결과 이미지는 다운로드할 수 있게 24시간 보관한다. 모두 메모리에만 둔다.
- requestId를 받은 요청은 24시간 기억해 두고, 웹이 타임아웃 때 보내는 중지 요청(AI-04)을 받는다.
"""

import threading
import time
import uuid
from dataclasses import dataclass, field

from src.pipelines.serving.common.validation import ApiError

# 생성 종류. 이미지(/generate), 이미지 수정(/edit), 광고 문구(/copy)는 각자 한 줄을 써서 서로 기다리지 않는다.
IMAGES = "images"
EDIT = "edit"
COPY = "copy"

# 요청을 받은 때부터 끝날 때까지의 서버 상한. 웹 대기 한도(/generate 900초, /edit 360초, /copy 180초)보다 짧아야 웹이 항상 서버의 응답을 받는다.
# 수정은 이미지 1장, 문구는 글 1건이라 짧게 둔다. 여러 장 수정이 잇달아 시간 초과가 나도 오래 붙잡지 않는다.
# 모델팀 측정(2026-12-02 실험보고서): 12세트 기본 품질 564~633초(매장명 넣기 포함 약 643초), 다시 그리기 5회가 돈 실행도 586초.
# 이미지 1장 적용은 기본 146초. 가장 긴 643초에 약 25% 여유를 두었다.
SERVER_TIMEOUT_SECONDS = {IMAGES: 800, EDIT: 300, COPY: 120}
# 생성은 처리 중 1개만 받고 대기시키지 않는다. 기다린 시간도 서버 상한에 들어가서, 늦게 시작하면 비용만 쓰고 시간 초과가 된다.
MAX_PENDING_GENERATE = 1
# 수정·문구는 짧아서 줄마다 처리 중 1개 + 대기 2개까지 받는다.
MAX_PENDING_SHORT = 3
# 429를 받은 쪽이 다시 시도하기까지 기다릴 시간. 생성은 오래 걸리므로 더 길게 알린다.
GENERATE_RETRY_AFTER_SECONDS = 60
SHORT_RETRY_AFTER_SECONDS = 10
# 차례를 기다리는 요청이 중지 요청을 확인하는 간격
CANCEL_CHECK_SECONDS = 0.1
RESULT_TTL_SECONDS = 24 * 60 * 60

FAILED_MESSAGES = {
    IMAGES: "광고를 만들지 못했습니다. 다시 시도해 주세요.",
    EDIT: "광고를 수정하지 못했습니다. 다시 시도해 주세요.",
    COPY: "광고 문구를 만들지 못했습니다. 다시 시도해 주세요.",
}


@dataclass(frozen=True)
class Job:
    """입력 검사를 통과한 요청 하나. files는 보낸 순서 그대로다."""

    kind: str
    fields: dict[str, str]
    files: list[bytes]
    received_at: float
    # 웹 백엔드가 보낸 requestId. 없으면 중지 요청을 받을 수 없다.
    request_id: str | None = None
    # 중지 요청을 받으면 켜진다. 처리(produce)는 단계 사이에 이것을 보고 멈춘다.
    cancelled: threading.Event = field(default_factory=threading.Event, compare=False)


@dataclass
class TrackedRequest:
    """중지 요청에 답하려고 기억해 두는 requestId 하나의 상태."""

    cancelled: threading.Event
    received_wall_time: float = field(default_factory=time.time)
    finished: bool = False


@dataclass
class Output:
    """처리 결과. 이미지(results)나 광고 문구(copy) 중 하나만 채운다."""

    results: list[dict] = field(default_factory=list)
    copy: dict | None = None


@dataclass
class Generation:
    kind: str
    received_at: float
    started_at: float
    finished_at: float
    output: Output
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    finished_wall_time: float = field(default_factory=time.time)


def timeout_error(kind: str) -> ApiError:
    # 서빙은 TIMEOUT을 보내고, 웹 백엔드가 사용자에게 GENERATION_TIMEOUT으로 바꿔 보낸다.
    return ApiError(
        "TIMEOUT", f"처리 시간이 {SERVER_TIMEOUT_SECONDS[kind]}초를 넘었습니다. 다시 시도해 주세요.", 504
    )


def stop_if_cancelled(cancelled: threading.Event, kind: str) -> None:
    """중지 요청(AI-04)을 받았으면 다음 단계로 넘어가지 않는다. 원래 요청은 504 TIMEOUT으로 끝난다."""
    if cancelled.is_set():
        raise timeout_error(kind)


def failed_error(kind: str) -> ApiError:
    return ApiError("GENERATION_FAILED", FAILED_MESSAGES[kind], 502)


class Lane:
    """한 번에 하나씩 처리하는 줄. 처리 중과 대기 중을 합쳐 max_pending개까지 받는다."""

    def __init__(self, max_pending: int, retry_after: int) -> None:
        self.slots = threading.BoundedSemaphore(max_pending)
        self.turn = threading.Lock()
        self.retry_after = retry_after


class Generator:
    """줄 서기와 결과 보관을 맡는다. 실제 처리(produce)는 목업과 실제 서버가 각자 구현한다."""

    def __init__(self) -> None:
        self.lanes = {
            IMAGES: Lane(MAX_PENDING_GENERATE, GENERATE_RETRY_AFTER_SECONDS),
            EDIT: Lane(MAX_PENDING_SHORT, SHORT_RETRY_AFTER_SECONDS),
            COPY: Lane(MAX_PENDING_SHORT, SHORT_RETRY_AFTER_SECONDS),
        }
        self.lock = threading.Lock()
        self.generations: dict[str, Generation] = {}
        self.requests: dict[str, TrackedRequest] = {}

    def produce(self, job: Job, deadline: float) -> Output:
        """deadline(time.monotonic 기준)까지 처리한다. 넘으면 timeout_error를 낸다."""
        raise NotImplementedError

    def generate(self, job: Job) -> Generation:
        """자리가 없으면 바로 거절하고, 있으면 차례를 기다렸다가 생성한다."""
        self.track(job)
        try:
            lane = self.lanes[job.kind]
            if not lane.slots.acquire(blocking=False):
                raise ApiError(
                    "QUEUE_FULL",
                    "지금 처리 중인 요청이 많습니다. 잠시 후 다시 시도해 주세요.",
                    429,
                    retry_after=lane.retry_after,
                )
            try:
                return self.run_in_turn(lane, job)
            finally:
                lane.slots.release()
        finally:
            with self.lock:
                self.mark_finished(job)

    def wait_for_turn(self, lane: Lane, job: Job, deadline: float) -> None:
        """차례를 기다리는 동안에도 중지 요청을 확인한다. 중지된 요청은 시작하지 않는다."""
        while not job.cancelled.is_set():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            if lane.turn.acquire(timeout=min(remaining, CANCEL_CHECK_SECONDS)):
                return
        raise timeout_error(job.kind)

    def run_in_turn(self, lane: Lane, job: Job) -> Generation:
        deadline = job.received_at + SERVER_TIMEOUT_SECONDS[job.kind]
        self.wait_for_turn(lane, job, deadline)
        try:
            if job.cancelled.is_set():
                raise timeout_error(job.kind)
            started_at = time.monotonic()
            output = self.produce(job, deadline)
            generation = Generation(job.kind, job.received_at, started_at, time.monotonic(), output)
        finally:
            lane.turn.release()
        # 중지 확인과 끝 표시를 한 번에 해서, "cancelled"라고 답한 요청이 결과를 돌려주는 일이 없게 한다.
        # 중지된 요청은 결과를 보관하지 않고 504 TIMEOUT으로 끝낸다.
        with self.lock:
            if job.cancelled.is_set():
                raise timeout_error(job.kind)
            self.mark_finished(job)
        # 다운로드할 이미지가 있는 결과만 보관한다.
        if output.results:
            self.keep(generation)
        return generation

    def track(self, job: Job) -> None:
        if job.request_id is None:
            return
        with self.lock:
            self.remove_expired()
            # 웹은 요청마다 새 ID를 만든다. 같은 ID가 다시 오면 마지막 요청을 중지 대상으로 삼는다.
            self.requests[job.request_id] = TrackedRequest(job.cancelled)

    def mark_finished(self, job: Job) -> None:
        """self.lock을 잡은 채로 부른다."""
        tracked = self.requests.get(job.request_id) if job.request_id else None
        if tracked is not None and tracked.cancelled is job.cancelled:
            tracked.finished = True

    def cancel(self, request_id: str) -> str:
        """AI-04. 대기 중이면 시작하지 않고, 처리 중이면 진행 중인 단계가 끝난 뒤 멈추게 한다.

        이미 중지한 요청은 다시 보내도 cancelled, 성공·실패로 끝난 요청은 already_finished.
        """
        with self.lock:
            self.remove_expired()
            tracked = self.requests.get(request_id)
            if tracked is None:
                raise ApiError("REQUEST_NOT_FOUND", "중지할 요청을 찾지 못했습니다.", 404)
            if tracked.cancelled.is_set():
                return "cancelled"
            if tracked.finished:
                return "already_finished"
            tracked.cancelled.set()
            return "cancelled"

    def keep(self, generation: Generation) -> None:
        with self.lock:
            self.remove_expired()
            self.generations[generation.id] = generation

    def result_png(self, generation_id: str, number: int) -> bytes:
        with self.lock:
            self.remove_expired()
            generation = self.generations.get(generation_id)
        if generation is None or not 1 <= number <= len(generation.output.results):
            raise ApiError(
                "RESULT_NOT_FOUND", "결과를 찾을 수 없습니다. 보관 기간이 지났을 수 있습니다.", 404
            )
        return generation.output.results[number - 1]["png"]

    def remove_expired(self) -> None:
        now = time.time()
        self.generations = {
            generation_id: generation
            for generation_id, generation in self.generations.items()
            if now - generation.finished_wall_time < RESULT_TTL_SECONDS
        }
        # requestId도 결과와 같은 기간만 기억한다.
        self.requests = {
            request_id: tracked
            for request_id, tracked in self.requests.items()
            if now - tracked.received_wall_time < RESULT_TTL_SECONDS
        }
