"""Langfuse 실험 공유 테스트 (네트워크 없음 - 가짜 클라이언트로 무엇을 보내는지만 봐요).
팀 결정: 모델 · 토큰 · 시간 · 비용 · 오류 숫자만. 프롬프트 · 사진 · 답변 · 매장 정보는 보내지 않아요."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src", "pipelines", "model"))

from nailshot import tracing  # noqa: E402


class Obs:
    def __init__(self, name, **kw):
        self.name, self.kw, self.children, self.scores, self.updates, self.ended = name, kw, [], {}, {}, False

    def start_observation(self, name, **kw):
        c = Obs(name, **kw)
        self.children.append(c)
        return c

    def update(self, **kw):
        self.updates.update(kw)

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
ITEMS = [{"세트": 1, "상태": "완료", "총 걸린 시간(초)": 200.0, "레퍼런스": "블랙체리-1.png"},
         {"세트": 2, "상태": "실패: 오류"}]
STEPS = [{"세트": "전체", "단계": "세트 나누기 (luna)", "모델": "gpt-6-luna", "입력 토큰": 100, "출력 토큰": 20,
          "비용(USD)": 0.001, "걸린 시간(초)": 3.0},
         {"세트": 1, "단계": "장면 사진 네일 · 배경 (Image-2)", "모델": "gpt-image-2", "입력 토큰": 14000,
          "출력 토큰": 1500, "비용(USD)": 0.149, "걸린 시간(초)": 34.8},
         {"세트": 2, "단계": "디자인 인식 · 손 고르기 (luna)", "모델": "gpt-6-luna", "입력 토큰": None,
          "출력 토큰": None, "비용(USD)": None, "걸린 시간(초)": None}]


def _all(o):
    yield o
    for c in o.children:
        yield from _all(c)


def test_one_trace_per_run_with_numbers_only():
    lf = FakeLangfuse()
    tracing.send_run(lf, "20261207_1", SUMMARY, ITEMS, STEPS)
    (root,) = lf.children
    assert root.name == "nailshot 실험 20261207_1" and root.ended and not lf.flushed, "응답을 기다리지 않아요"
    sets = [c for c in root.children if c.kw["as_type"] == "span"]
    assert [s.name for s in sets] == ["세트 1", "세트 2"]
    (scene,) = sets[0].children
    assert scene.kw["model"] == "gpt-image-2" and scene.kw["usage_details"] == {"input": 14000, "output": 1500}
    assert scene.kw["cost_details"] == {"total": 0.149}
    assert sets[1].children[0].kw["usage_details"] is None, "모르는 토큰은 비워 둬요"
    assert sets[1].updates.get("level") == "ERROR" and not sets[0].updates, "오류만 남겨요"
    assert [c.name for c in root.children if c.kw["as_type"] == "generation"] == ["세트 나누기 (luna)"]
    assert root.scores == {"총 비용(USD)": 0.5, "총 걸린 시간(초)": 240.0, "[평가] 손가락 배정 정확도": 0.75,
                           "[검수] 승인률": 0.5}, "숫자 평가 · 검수 · 비용 · 시간만 점수로"
    for o in _all(root):
        assert not ({"input", "output", "metadata"} & set(o.kw) | {"input", "output"} & set(o.updates)), o.name


def test_post_sends_no_store_info_or_caption():
    lf = FakeLangfuse()
    tracing._client, old = lf, tracing._client
    os.environ["LANGFUSE_PUBLIC_KEY"], os.environ["LANGFUSE_SECRET_KEY"] = "pk", "sk"
    try:
        tracing.share_post("gpt-5.4-mini", {"input": 900, "output": 300, "usd": 0.002}, 4.2)
    finally:
        tracing._client = old
        del os.environ["LANGFUSE_PUBLIC_KEY"], os.environ["LANGFUSE_SECRET_KEY"]
    (g,) = lf.children
    assert g.kw["usage_details"] == {"input": 900, "output": 300} and g.kw["cost_details"] == {"total": 0.002}
    assert "input" not in g.kw and "output" not in g.kw


def test_mask_hides_any_content():
    assert tracing.drop_content(data={"prompt": "secret"}) == "[기록 안 함]"


def test_nothing_sent_without_keys(monkeypatch):
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)
    assert tracing.langfuse_client() is None
