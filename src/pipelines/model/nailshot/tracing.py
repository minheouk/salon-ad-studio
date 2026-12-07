"""Langfuse 로 실험 결과를 팀(모델 · 서빙 · 서비스)과 공유해요.

.env 에 LANGFUSE_PUBLIC_KEY · LANGFUSE_SECRET_KEY 가 있을 때만 보내요 (없으면 아무것도 안 보내요).
서버 주소 = LANGFUSE_BASE_URL (없으면 Langfuse Cloud EU). 어느 팀 서버에서 돌렸는지 =
LANGFUSE_TRACING_ENVIRONMENT (예: model, serving, service). 세 값 모두 Langfuse 패키지가 직접 읽어요.

보내는 것: 실행 1번 = trace 1개.
  - 요약(실험 보고서의 '요약' 시트) · 세트마다 결과 칸 · luna / Image-2 호출마다 모델 · 토큰 · 비용 · 시간
  - 평가 · 자동 검수 숫자는 점수(score)로
  - 사진은 AI 가 만든 세트 결과(레퍼런스 장면 사진 + 동그란 사진)만. 고객이 올린 원본 사진과
    그 위에 배지를 얹은 가격표는 보내지 않아요.
인스타 게시물 작성은 따로 trace 1개 (매장 정보 · 쓴 글 · 비용).
flush() 로 기다리지 않아요: Langfuse 패키지가 백그라운드에서 몇 초마다 보내요.
Langfuse 서버가 느리거나 꺼져 있어도 생성 결과 · 인스타 글 응답이 늦어지지 않게."""
import io
import os
import threading
import time

_lock = threading.Lock()
_client = None
_warned = False


def tracing_on():
    """키가 있으면 True (결과 사진을 모아 둘지 정할 때)."""
    return bool(os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY"))


def langfuse_client():
    """Langfuse 클라이언트 (프로세스에 1개) 또는 None (키가 없거나 패키지가 없을 때)."""
    global _client, _warned
    if not tracing_on():
        return None
    with _lock:
        if _client is None:
            try:
                from langfuse import Langfuse
            except ImportError:               # requirements.txt 에 아직 없어서 팀원 PC 에 없을 수 있어요
                if not _warned:
                    print("  ! Langfuse 키는 있지만 langfuse 패키지가 없어요: pip install langfuse")
                    _warned = True
                return None
            _client = Langfuse()
        return _client


def jpeg_bytes(img, long_side=1024, quality=85):
    """결과 사진 -> Langfuse 에 올릴 JPEG (긴 쪽 long_side 까지 줄여 용량을 아껴요)."""
    from PIL import Image
    im = img.convert("RGB").copy()
    im.thumbnail((long_side, long_side), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def _media(data):
    from langfuse.media import LangfuseMedia
    return LangfuseMedia(content_bytes=data, content_type="image/jpeg")


def _end(obs, seconds):
    """보고서는 끝난 뒤에 보내서 시작 시각은 지금이에요. 길이만 실제 걸린 시간으로 맞춰요."""
    obs.end(end_time=time.time_ns() + int(float(seconds or 0) * 1e9))


def _step_obs(parent, s):
    """보고서 '단계별 비용·시간' 한 줄 -> 그 아래 generation 1개 (걸린 시간만큼 길이)."""
    usage = {k: int(s[c]) for k, c in (("input", "입력 토큰"), ("output", "출력 토큰")) if s.get(c) is not None}
    g = parent.start_observation(
        name=s["단계"], as_type="generation", model=s.get("모델") or None, usage_details=usage or None,
        cost_details={"total": float(s["비용(USD)"])} if s.get("비용(USD)") is not None else None,
        metadata={k: s.get(k) for k in ("시각", "품질", "크기", "걸린 시간(초)", "비용(원)") if s.get(k) not in (None, "")})
    _end(g, s.get("걸린 시간(초)"))


def _scores(root, summary):
    """요약의 [평가] · [검수] 숫자 + 총 비용 · 시간 -> trace 점수 (실행끼리 비교 · 그래프용)."""
    for k, v in summary.items():
        keep = str(k).startswith(("[평가]", "[검수]")) or k in ("총 비용(USD)", "총 걸린 시간(초)")
        if keep and isinstance(v, (int, float)) and not isinstance(v, bool):
            root.score_trace(name=str(k), value=float(v))


def send_run(lf, report_id, summary, items, steps, images):
    """실험 1번 -> trace 1개. images = {세트 번호: 결과 사진 JPEG 바이트}."""
    root = lf.start_observation(name=f"nailshot 실험 {report_id}", as_type="span",
                                input={k: v for k, v in summary.items() if not str(k).startswith(("[평가]", "[검수]"))},
                                metadata={"실험 번호": report_id})
    for it in items:
        n = it.get("세트")
        sp = root.start_observation(name=f"세트 {n}", as_type="span", input=it)
        for s in steps:
            if s.get("세트") == n:
                _step_obs(sp, s)
        pic = images.get(n)
        sp.update(output={"상태": it.get("상태"), **({"결과 사진": _media(pic)} if pic else {})})
        _end(sp, it.get("총 걸린 시간(초)"))
    for s in steps:
        if s.get("세트") == "전체":                  # 세트 나누기 · 가격 읽기처럼 사진 전체에 한 번
            _step_obs(root, s)
    root.update(output=summary)
    _scores(root, summary)
    _end(root, summary.get("총 걸린 시간(초)"))


def share_run(report_id, summary, items, steps, images):
    """키가 있으면 보내요. 실패해도 생성 결과 · 엑셀 보고서에는 영향 없어요."""
    lf = langfuse_client()
    if lf is None:
        return
    try:
        send_run(lf, report_id, summary, items, steps, images)
        print(f"  Langfuse 로 실험 기록 보내는 중: nailshot 실험 {report_id} (실패하면 서버 창에 'API error')")
    except Exception as e:
        print(f"  ! Langfuse 에 실험 기록을 보내지 못했어요: {type(e).__name__}: {e}")


def share_post(profile, n_images, result, model_name, usage, seconds):
    """인스타 게시물 작성 1번 -> trace 1개 (매장 정보 · 쓴 글 · 토큰 · 비용)."""
    lf = langfuse_client()
    if lf is None:
        return
    try:
        g = lf.start_observation(
            name="인스타 게시물 작성", as_type="generation", model=model_name,
            input={"매장 정보": profile, "최종 이미지 수": n_images}, output=result,
            usage_details={k: int(usage[k]) for k in ("input", "output") if usage.get(k) is not None} or None,
            cost_details={"total": float(usage["usd"])} if usage.get("usd") is not None else None)
        _end(g, seconds)
    except Exception as e:
        print(f"  ! Langfuse 에 게시물 기록을 보내지 못했어요: {type(e).__name__}: {e}")
