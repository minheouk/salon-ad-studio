"""Langfuse 로 모델팀 실험 기록을 팀과 공유해요 (숫자만).

기록 범위 (팀 결정):
  모델 이름 · 토큰 · 걸린 시간 · 비용 · 오류만 남겨요. 프롬프트 · 사진 · 답변 내용은 보내지 않고,
  혹시 들어가도 '[기록 안 함]' 으로 지워요 (mask). 실험 사진에 실제 매장 사진이 섞여 있어서요.
  mask 보다 먼저 사진을 따로 올리는 Langfuse media upload 도 꺼요 (LANGFUSE_MEDIA_UPLOAD_ENABLED=false).

켜지는 조건: .env 에 LANGFUSE_PUBLIC_KEY · LANGFUSE_SECRET_KEY 가 둘 다 있을 때 (tracing_on).
langfuse 패키지는 루트 requirements.txt 에 있지만, 키가 없는 환경(서비스 · 서빙)에서는 클라이언트를 만들지 않아 아무것도 보내지 않아요.
서버 주소 = LANGFUSE_BASE_URL (팀: https://us.cloud.langfuse.com). Langfuse 패키지가 직접 읽어요.

OpenAI 호출 하나하나는 openai_model._openai_client 가 기록해요 (OpenAI-generation · OpenAI-image-edit).
여기서는 실행 1번 = trace 1개로, 세트마다 단계별 토큰 · 비용 · 시간과 평가 · 검수 숫자(score)를 묶어요.
flush() 로 기다리지 않아요: Langfuse 패키지가 백그라운드에서 보내서 생성 응답이 늦어지지 않아요."""
import os
import threading
import time

HIDDEN = "[기록 안 함]"

_lock = threading.Lock()
_client = None


def drop_content(*, data, **kwargs):
    """Langfuse 기록에서 프롬프트 · 사진 · 답변 내용을 지워요. 모델 · 토큰 · 시간 · 비용 숫자는 남아요."""
    return HIDDEN


def tracing_on():
    """키가 있으면 True."""
    return bool(os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY"))


def langfuse_client():
    """마스크를 넣은 Langfuse 클라이언트 (프로세스에 1개) 또는 None (키가 없을 때 - 서비스 · 서빙).
    OpenAI 호출 기록(openai_model._openai_client)과 실행 기록(share_run · share_post)이 같이 써요."""
    global _client
    if not tracing_on():
        return None
    with _lock:
        if _client is None:
            # Langfuse 는 mask 를 적용하기 전에 입력 속 base64 사진을 찾아 따로 올려요(media upload).
            # 화면에는 '[기록 안 함]' 으로 보여도 매장 사진이 Langfuse 에 저장되므로 꺼요. 클라이언트를 만들기 전에 정해야 해요.
            os.environ["LANGFUSE_MEDIA_UPLOAD_ENABLED"] = "false"
            from langfuse import Langfuse     # 키가 있을 때만 불러와요
            _client = Langfuse(mask=drop_content)
        return _client


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _end(obs, seconds):
    """보고서는 끝난 뒤에 보내서 시작 시각은 지금이에요. 길이만 실제 걸린 시간으로 맞춰요."""
    obs.end(end_time=time.time_ns() + int(float(seconds or 0) * 1e9))


def _step_obs(parent, s):
    """보고서 '단계별 비용·시간' 한 줄 -> generation 1개 (모델 · 토큰 · 비용 · 걸린 시간만)."""
    usage = {k: int(s[c]) for k, c in (("input", "입력 토큰"), ("output", "출력 토큰")) if _num(s.get(c))}
    g = parent.start_observation(
        name=s["단계"], as_type="generation", model=s.get("모델") or None, usage_details=usage or None,
        cost_details={"total": float(s["비용(USD)"])} if _num(s.get("비용(USD)")) else None)
    _end(g, s.get("걸린 시간(초)"))


def _scores(root, summary):
    """요약의 [평가] · [검수] 숫자 + 총 비용 · 시간 -> trace 점수 (실행끼리 비교 · 그래프용)."""
    for k, v in summary.items():
        keep = str(k).startswith(("[평가]", "[검수]")) or k in ("총 비용(USD)", "총 걸린 시간(초)")
        if keep and _num(v):
            root.score_trace(name=str(k), value=float(v))


def _failed(it):
    st = str(it.get("상태") or "")
    return st.startswith("실패") or st.startswith("오류")


def send_run(lf, report_id, summary, items, steps):
    """실험 1번 -> trace 1개. 입력 · 출력(사진 · 글)은 보내지 않아요."""
    root = lf.start_observation(name=f"nailshot 실험 {report_id}", as_type="span")
    for it in items:
        n = it.get("세트")
        sp = root.start_observation(name=f"세트 {n}", as_type="span")
        for s in steps:
            if s.get("세트") == n:
                _step_obs(sp, s)
        if _failed(it):                                # 오류는 남겨요 (팀 결정)
            sp.update(level="ERROR", status_message=str(it.get("상태"))[:300])
        _end(sp, it.get("총 걸린 시간(초)"))
    for s in steps:
        if s.get("세트") == "전체":                  # 세트 나누기 · 가격 읽기처럼 사진 전체에 한 번
            _step_obs(root, s)
    _scores(root, summary)
    _end(root, summary.get("총 걸린 시간(초)"))


def share_run(report_id, summary, items, steps):
    """켜져 있으면 보내요. 실패해도 생성 결과 · 엑셀 보고서에는 영향 없어요."""
    lf = langfuse_client()
    if lf is None:
        return
    try:
        send_run(lf, report_id, summary, items, steps)
        print(f"  Langfuse 로 실험 숫자 기록 보내는 중: nailshot 실험 {report_id}")
    except Exception as e:
        print(f"  ! Langfuse 에 실험 기록을 보내지 못했어요: {type(e).__name__}: {e}")


def share_post(model_name, usage, seconds):
    """인스타 게시물 작성 1번 -> generation 1개 (모델 · 토큰 · 비용 · 시간만, 매장 정보 · 글은 안 보내요)."""
    lf = langfuse_client()
    if lf is None:
        return
    try:
        g = lf.start_observation(
            name="인스타 게시물 작성", as_type="generation", model=model_name,
            usage_details={k: int(usage[k]) for k in ("input", "output") if _num(usage.get(k))} or None,
            cost_details={"total": float(usage["usd"])} if _num(usage.get("usd")) else None)
        _end(g, seconds)
    except Exception as e:
        print(f"  ! Langfuse 에 게시물 기록을 보내지 못했어요: {type(e).__name__}: {e}")
