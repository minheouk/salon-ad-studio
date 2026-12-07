"""실행 중인 광고 요청과 현재 서빙 호출의 취소 상태를 관리합니다."""

from contextlib import contextmanager
from threading import Lock, Thread
from uuid import uuid4

from .model_api import ModelError, generation_timeout


class AdRequest:
    """한 웹 요청의 취소와 결과 확정을 직렬화합니다."""

    # 모델의 활성 호출 하나만 취소 대상으로 추적합니다.
    def __init__(self, model, owner, request_id):
        self.model = model
        self.owner = owner
        self.request_id = request_id
        self.expires = None
        self.lock = Lock()
        self.active = None
        self.stopped = False
        self.finished = False

    # 멈춘 요청의 후속 모델 호출과 결과 반영을 차단합니다.
    def check(self):
        with self.lock:
            if self.stopped:
                raise generation_timeout()

    # 결과를 확정하기 직전 취소 요청과의 순서를 결정합니다.
    def finish(self):
        with self.lock:
            if self.stopped:
                raise generation_timeout()
            self.finished = True

    # 현재 장의 호출을 등록하고 504를 만난 시도 전체를 중지합니다.
    @contextmanager
    def calling(self, *, generate):
        request_id = self.request_id if generate else str(uuid4())
        with self.lock:
            if self.stopped:
                raise generation_timeout()
            self.active = request_id
        try:
            yield request_id
            self.check()
        except ModelError as error:
            if error.status == 504:
                self.cancel()
                raise
            self.check()
            raise
        finally:
            with self.lock:
                self.active = None

    # 웹 응답은 서빙 취소 응답을 기다리지 않습니다.
    def cancel(self):
        with self.lock:
            if self.stopped or self.finished:
                return
            self.stopped = True
            if self.model and self.active:
                Thread(target=self.model.cancel, args=(self.active,), daemon=True).start()
