"""Langfuse 기록 테스트 (네트워크 없음 - 가짜 클라이언트로 무엇을 보내는지만 봐요).

팀 결정: 모델 · 토큰 · 비용 · 시간 · 오류만. 프롬프트 · 사진 · 답변은 넘기지 않아요."""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src", "pipelines", "model"))

from nailshot import tracing
from nailshot.report import RunReport


class Obs:
    def __init__(self, name, **kw):
        self.name, self.kw, self.children, self.scores, self.updates, self.ended = name, kw, [], {}, [], False

    def start_observation(self, name, **kw):
        c = Obs(name, **kw)
        self.children.append(c)
        return c

    def update(self, **kw):
        self.updates.append(kw)

    def score(self, name, value):
        self.scores[name] = value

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


SUMMARY = {"실험 번호": "20261207_1", "업로드 사진": "오라네일_매장사진.png", "추가 요청(원문)": "겨울 네일 4만원", "총 비용(USD)": 0.5, "총 걸린 시간(초)": 240.0,
           "[평가] 손가락 배정 정확도": 0.75, "[검수] 승인률": 0.5, "[평가] 정답 기준": "luna 심사", "세트 수": 2}
ITEMS = [{"세트": 1, "상태": "완료", "총 걸린 시간(초)": 200.0, "세트 비용(USD)": 0.149},
         {"세트": 2, "상태": "실패: 오류"}]
STEPS = [{"세트": "전체", "단계": "세트 나누기 (luna)", "모델": "gpt-6-luna", "입력 토큰": 100, "출력 토큰": 20,
          "비용(USD)": 0.001, "걸린 시간(초)": 3.0},
         {"세트": 1, "단계": "장면 사진 네일 · 배경 (Image-2)", "모델": "gpt-image-2", "입력 토큰": 14000,
          "출력 토큰": 1500, "비용(USD)": 0.149, "걸린 시간(초)": 34.8},
         {"세트": 2, "단계": "디자인 인식 · 손 고르기 (luna)", "모델": "gpt-6-luna", "입력 토큰": None,
          "출력 토큰": None, "비용(USD)": None, "걸린 시간(초)": None}]


@pytest.fixture
def fake_lf(monkeypatch):
    lf = FakeLangfuse()
    monkeypatch.setattr(tracing, "langfuse_client", lambda: lf)
    return lf


def test_one_trace_per_run_with_sets_steps_and_scores():
    lf = FakeLangfuse()
    tracing.send_run(lf, "20261207_1", SUMMARY, ITEMS, STEPS)
    (root,) = lf.children
    assert root.name == "nailshot 실험 20261207_1" and root.ended and not lf.flushed, "응답을 기다리지 않아요"
    sets = [c for c in root.children if c.name in ("세트 1", "세트 2")]
    assert [s.name for s in sets] == ["세트 1", "세트 2"]
    (scene,) = sets[0].children
    assert scene.name == "장면 사진 네일 · 배경 (Image-2)" and scene.kw["as_type"] == "span"
    assert "cost_details" not in scene.kw, "비용은 호출 generation 에만 (두 번 더해지지 않게)"
    assert sets[0].scores == {"세트 비용(USD)": 0.149} and sets[1].scores == {}
    assert sets[1].updates and sets[1].updates[-1]["level"] == "ERROR", "실패한 세트는 ERROR"
    assert [c.name for c in root.children if c not in sets] == ["세트 나누기 (luna)"], "전체 단계는 실행 바로 아래"
    assert root.scores == {"총 비용(USD)": 0.5, "총 걸린 시간(초)": 240.0, "[평가] 손가락 배정 정확도": 0.75,
                           "[검수] 승인률": 0.5}, "숫자 평가 · 검수 · 비용 · 시간만 점수로"
    for u in [u for c in [root, *sets] for u in c.updates]:
        assert "input" not in u and "output" not in u, "입력 · 출력은 보내지 않아요"


def _everything_sent(obs):
    """가짜 Langfuse 에 남은 이름 · 인자 · update 전부를 글자로 (보내면 안 되는 글이 섞였는지 찾기용)"""
    parts = [obs.name, repr(obs.kw), repr(obs.updates), repr(obs.scores)]
    return " ".join(parts + [_everything_sent(c) for c in obs.children])


def test_run_sends_no_photo_name_or_request_text():
    lf = FakeLangfuse()
    tracing.send_run(lf, "20261207_1", SUMMARY, ITEMS, STEPS)
    sent = _everything_sent(lf)
    for secret in ("오라네일_매장사진.png", "겨울 네일 4만원", "luna 심사"):
        assert secret not in sent, f"{secret} 가 Langfuse 로 나가요"


def test_record_call_keeps_only_numbers(fake_lf):
    with tracing.record_call("OpenAI-image-edit", "gpt-image-2") as rec:
        rec(1500, 4000, 0.1311)
    (gen,) = fake_lf.children
    assert gen.kw == {"as_type": "generation", "model": "gpt-image-2"} and gen.ended, "입력 · 출력 인자가 없어요"
    assert gen.updates == [{"usage_details": {"input": 1500, "output": 4000}, "cost_details": {"total": 0.1311}}]
    assert not any(k in u for u in gen.updates for k in ("input", "output", "metadata")), "프롬프트 · 사진 · 답변 자리 없음"


def test_record_call_name_and_error(fake_lf):
    with pytest.raises(ValueError):
        with tracing.call_name("인스타 게시물 작성"):
            with tracing.record_call("OpenAI-generation", "gpt-6-luna"):
                raise ValueError("bad")
    (gen,) = fake_lf.children
    assert gen.name == "인스타 게시물 작성" and gen.ended
    assert gen.updates == [{"level": "ERROR", "status_message": "ValueError: bad"}]


def test_nothing_sent_without_keys(monkeypatch):
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)
    assert tracing.langfuse_client() is None
    with tracing.record_call("OpenAI-image-edit", "gpt-image-2") as rec:
        rec(1, 2, 0.1)
    RunReport({}).share()          # 키가 없으면 아무것도 안 해요


def test_report_share_sends_run(monkeypatch):
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk")
    sent = []
    monkeypatch.setattr("nailshot.report.share_run", lambda *a: sent.append(a))
    r = RunReport({})
    r.step(0, "장면 생성 (Image-2)", "gpt-image-2", 12.3, "medium", "1024x1280", 1500, 4000, 0.21)
    r.item(0, 상태="완료")
    r.share()
    (run,) = sent
    assert run[0] == r.id and run[3][0]["단계"] == "장면 생성 (Image-2)"


def test_media_upload_is_off_before_client_is_made(monkeypatch):
    """Langfuse 는 mask 전에 입력 속 사진을 따로 올려요. 클라이언트를 만들 때 이미 꺼져 있어야 해요."""
    import langfuse
    seen = {}

    class Recorder:
        def __init__(self, mask=None):
            seen["upload"] = os.environ.get("LANGFUSE_MEDIA_UPLOAD_ENABLED")
            seen["mask"] = mask

    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk")
    monkeypatch.setenv("LANGFUSE_MEDIA_UPLOAD_ENABLED", "true")
    monkeypatch.setattr(tracing, "_client", None)
    monkeypatch.setattr(langfuse, "Langfuse", Recorder)
    assert isinstance(tracing.langfuse_client(), Recorder)
    assert seen["upload"] == "false"
    assert seen["mask"](data="SECRET 프롬프트") == tracing.HIDDEN, "혹시 들어간 내용은 [기록 안 함] 으로 지워요"
