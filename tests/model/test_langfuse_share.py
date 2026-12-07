"""Langfuse 실험 공유 테스트 (네트워크 없음 - 가짜 클라이언트로 무엇을 보내는지만 봐요)."""

import os
import sys

from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src", "pipelines", "model"))

from nailshot import tracing  # noqa: E402
from nailshot.report import RunReport  # noqa: E402


class Obs:
    def __init__(self, name, **kw):
        self.name, self.kw, self.children, self.scores, self.output, self.ended = name, kw, [], {}, None, False

    def start_observation(self, name, **kw):
        c = Obs(name, **kw)
        self.children.append(c)
        return c

    def update(self, output=None, **kw):
        self.output = output

    def score_trace(self, name, value):
        self.scores[name] = value

    def end(self, end_time=None):
        self.ended = True


class FakeLangfuse(Obs):
    def __init__(self):
        super().__init__("client")
        self.flushed = False

    def flush(self):
        self.flushed = True


SUMMARY = {"실험 번호": "20261207_1", "업로드 사진": "42.png", "총 비용(USD)": 0.5, "총 걸린 시간(초)": 240.0,
           "[평가] 손가락 배정 정확도": 0.75, "[검수] 승인률": 0.5, "[평가] 정답 기준": "luna 심사", "세트 수": 2}
ITEMS = [{"세트": 1, "상태": "완료", "총 걸린 시간(초)": 200.0}, {"세트": 2, "상태": "실패: 오류"}]
STEPS = [{"세트": "전체", "단계": "세트 나누기 (luna)", "모델": "gpt-6-luna", "입력 토큰": 100, "출력 토큰": 20,
          "비용(USD)": 0.001, "걸린 시간(초)": 3.0},
         {"세트": 1, "단계": "장면 사진 네일 · 배경 (Image-2)", "모델": "gpt-image-2", "입력 토큰": 14000,
          "출력 토큰": 1500, "비용(USD)": 0.149, "걸린 시간(초)": 34.8},
         {"세트": 2, "단계": "디자인 인식 · 손 고르기 (luna)", "모델": "gpt-6-luna", "입력 토큰": None,
          "출력 토큰": None, "비용(USD)": None, "걸린 시간(초)": None}]


def test_one_trace_per_run_with_sets_steps_and_scores():
    lf = FakeLangfuse()
    tracing.send_run(lf, "20261207_1", SUMMARY, ITEMS, STEPS, {1: tracing.jpeg_bytes(Image.new("RGB", (64, 80)))})
    (root,) = lf.children
    assert root.name == "nailshot 실험 20261207_1" and root.ended and not lf.flushed, "응답을 기다리지 않아요"
    sets = [c for c in root.children if c.kw["as_type"] == "span"]
    assert [s.name for s in sets] == ["세트 1", "세트 2"]
    (scene,) = sets[0].children
    assert scene.kw["as_type"] == "generation" and scene.kw["model"] == "gpt-image-2"
    assert scene.kw["usage_details"] == {"input": 14000, "output": 1500} and scene.kw["cost_details"] == {"total": 0.149}
    assert sets[1].children[0].kw["usage_details"] is None, "모르는 토큰은 비워 둬요"
    steps = [c.name for c in root.children if c.kw["as_type"] == "generation"]
    assert steps == ["세트 나누기 (luna)"], "전체 단계는 실행 바로 아래"
    assert "결과 사진" in sets[0].output and "결과 사진" not in sets[1].output
    assert root.scores == {"총 비용(USD)": 0.5, "총 걸린 시간(초)": 240.0, "[평가] 손가락 배정 정확도": 0.75,
                           "[검수] 승인률": 0.5}, "숫자 평가 · 검수 · 비용 · 시간만 점수로"


def test_nothing_sent_or_kept_without_keys(monkeypatch):
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)
    assert tracing.langfuse_client() is None
    r = RunReport({})
    r.add_result_image(0, Image.new("RGB", (64, 80)))
    assert r.images == {}, "키가 없으면 결과 사진도 모아 두지 않아요"


def test_result_image_kept_small_with_keys(monkeypatch):
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk")
    r = RunReport({})
    r.add_result_image(0, Image.new("RGB", (1600, 2000)))
    im = Image.open(__import__("io").BytesIO(r.images[1]))
    assert im.format == "JPEG" and max(im.size) == 1024
