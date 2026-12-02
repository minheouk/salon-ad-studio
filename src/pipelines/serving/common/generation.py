"""목업과 실제 서빙 API가 같이 쓰는 생성 처리.

- 요청 하나를 받으면 끝날 때까지 기다렸다가 결과를 돌려준다 (동기 방식).
- 이미지 생성, 수정, 문구는 줄을 나눈다. 줄마다 한 번에 하나씩 처리하고, 가득 차면 새 요청을 거절한다.
- 결과 이미지는 다운로드할 수 있게 24시간 보관한다. 모두 메모리에만 둔다.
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

    def produce(self, job: Job, deadline: float) -> Output:
        """deadline(time.monotonic 기준)까지 처리한다. 넘으면 timeout_error를 낸다."""
        raise NotImplementedError

    def generate(self, job: Job) -> Generation:
        """자리가 없으면 바로 거절하고, 있으면 차례를 기다렸다가 생성한다."""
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

    def run_in_turn(self, lane: Lane, job: Job) -> Generation:
        deadline = job.received_at + SERVER_TIMEOUT_SECONDS[job.kind]
        if not lane.turn.acquire(timeout=max(0.0, deadline - time.monotonic())):
            raise timeout_error(job.kind)
        try:
            started_at = time.monotonic()
            output = self.produce(job, deadline)
            generation = Generation(job.kind, job.received_at, started_at, time.monotonic(), output)
        finally:
            lane.turn.release()
        # 다운로드할 이미지가 있는 결과만 보관한다.
        if output.results:
            self.keep(generation)
        return generation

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
