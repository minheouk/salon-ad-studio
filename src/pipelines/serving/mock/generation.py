"""목업 생성 처리. 모델을 부르지 않고 가짜 결과를 돌려준다."""

import time

from src.pipelines.serving.common.generation import (
    COPY,
    EDIT,
    Generator,
    Job,
    Output,
    failed_error,
    timeout_error,
)
from src.pipelines.serving.mock.fake_results import fake_ads, fake_copy, fake_edit

# 결과 이미지는 가격표 1장 + 네일 팁 최대 12장. 목업은 최대 장수로 만든다.
NAIL_TIP_COUNT = 12
# 웹에서 "처리 중" 화면을 볼 수 있도록 결과를 바로 주지 않고 이만큼 기다린다.
MOCK_DELAY_SECONDS = 3

# 프롬프트에 이 표시가 있으면 목업 처리가 그 상태로 끝난다. 웹의 실패·시간 초과 화면을 시험하는 용도.
FAILED_MARKER = "[mock:failed]"
TIMEOUT_MARKER = "[mock:timeout]"
# /copy는 원래 프롬프트를 받지 않지만, 실패 화면을 시험할 때만 prompt에 표시를 넣어 보낼 수 있다.
PROMPT_FIELDS = ("prompt", "commonPrompt", "imagePrompt")


class MockGenerator(Generator):
    def produce(self, job: Job, deadline: float) -> Output:
        prompt = " ".join(job.fields.get(name, "") for name in PROMPT_FIELDS)
        remaining = max(0.0, deadline - time.monotonic())
        # 끝난 뒤 시계를 다시 보지 않고 미리 판단한다. Windows의 monotonic 시계는 해상도가 낮아 경계에서 어긋난다.
        timed_out = TIMEOUT_MARKER in prompt or MOCK_DELAY_SECONDS >= remaining
        time.sleep(min(MOCK_DELAY_SECONDS, remaining))
        if timed_out:
            raise timeout_error(job.kind)
        if FAILED_MARKER in prompt:
            raise failed_error(job.kind)
        if job.kind == COPY:
            return Output(copy=fake_copy(job.fields))
        return Output(results=fake_edit() if job.kind == EDIT else fake_ads(NAIL_TIP_COUNT))
