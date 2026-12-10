"""실제 생성 처리. 요청 종류에 맞는 모델 처리를 부르고 오류를 API 형식으로 바꾼다."""

import copy
import threading
import time

from src.pipelines.serving.api.model_pipeline import UserError, api_error, edit_ad, generate_ads, write_copy
from src.pipelines.serving.common.generation import (
    COPY,
    EDIT,
    IMAGES,
    Generator,
    Job,
    Output,
    failed_error,
    timeout_error,
)
from src.pipelines.serving.common.validation import ApiError

# OpenAI 호출 1번의 제한 시간. 남은 시간이 이보다 짧으면, 결과를 버리게 될 호출을 시작하지 않는다.
CALL_TIMEOUT_SECONDS = {EDIT: 240, COPY: 90}
# 가격표 수정 요청이 매장 이름·가격을 바꾸려는 것인지 판단하는 글 호출의 제한 시간
JUDGE_TIMEOUT_SECONDS = 30
# 수정 전용 이미지 호출 자리. 생성과 나눠 써야 12세트 생성 중에도 수정이 밀리지 않는다.
EDIT_IMAGE_SLOTS = 1


def single_call_model(model, timeout: int):
    """수정·문구용 모델. 원래 모델을 얕게 복사해 비용 기록은 함께 쓰고, 자동 재시도만 끈다."""
    single = copy.copy(model)
    single.client = model.client.with_options(timeout=timeout, max_retries=0)
    return single


def prompt_field(job: Job) -> str:
    """입력 오류를 알릴 요청 필드. /edit은 보낸 프롬프트를, /copy는 프롬프트가 없으니 이미지를 가리킨다."""
    if job.kind == EDIT:
        return "imagePrompt" if "imagePrompt" in job.fields else "commonPrompt"
    return "prompt" if job.kind == IMAGES else "images"


class ModelGenerator(Generator):
    def __init__(self, model) -> None:
        super().__init__()
        self.model = model
        self.edit_model = single_call_model(model, CALL_TIMEOUT_SECONDS[EDIT])
        self.edit_model.slots = threading.Semaphore(EDIT_IMAGE_SLOTS)
        self.judge_model = single_call_model(model, JUDGE_TIMEOUT_SECONDS)
        self.copy_model = single_call_model(model, CALL_TIMEOUT_SECONDS[COPY])

    def produce(self, job: Job, deadline: float) -> Output:
        if deadline - time.monotonic() < CALL_TIMEOUT_SECONDS.get(job.kind, 0):
            raise timeout_error(job.kind)
        try:
            return self.call_model(job, deadline)
        except ApiError:
            raise
        except UserError as error:
            photo_field = "image" if job.kind == EDIT else "images"
            raise api_error(job.kind, error.code, error.msg, photo_field, prompt_field(job)) from error
        except Exception as error:
            # 모델 오류의 종류와 상관없이 웹은 정해진 오류 형식을 받아야 한다. 자세한 내용은 서버 창에만 남긴다.
            print(f"{job.kind} 처리 오류: {error!r}")
            raise failed_error(job.kind) from error

    def call_model(self, job: Job, deadline: float) -> Output:
        fields = {name: value.strip() for name, value in job.fields.items()}
        if job.kind == IMAGES:
            shop = fields.get("shop", "")
            results = generate_ads(self.model, job.files[0], fields["prompt"], shop, deadline, job.cancelled)
            return Output(results=results)
        if job.kind == EDIT:
            common, individual = fields.get("commonPrompt", ""), fields.get("imagePrompt", "")
            results = edit_ad(self.edit_model, self.judge_model, job.files[0], common, individual, job.cancelled)
            return Output(results=results)
        return Output(copy=write_copy(self.copy_model, job.files, fields))
