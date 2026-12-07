"""
네일샷 AI 모델 실험 서버 (OpenAI 버전) - 네일 팁 세트 사진 -> 장면 사진(nailhand)에 그 디자인을 입힌 결과
start_server.bat 로 실행하세요. 그래픽카드도, 학습도 필요 없어요.

  http://localhost:8002          모델 실험 화면 (web/banner.html)
  POST /api/banner_stream        사진 -> (세트 나누기 · 가격표) -> 세트마다 장면 사진에 입히기 (SSE)
  GET  /api/health · /api/usage · /api/scenes   서버 설정 · 사용량 · 장면 사진 목록
  서버는 이 PC(127.0.0.1)에서만 열려요. 다른 기기에서 쓰려면 SSH 포트 포워딩을 쓰세요.
  --open 을 주면 서버가 뜬 뒤 브라우저를 열어요. --port 를 안 주면 쓰이고 있는 포트는 건너뛰어요.

코드 위치 (nailshot/)  - 자세한 설명은 README.md
  app.py · banner.py · uploads.py · launch.py   웹 서버 · 배너 요청 흐름 · 올린 사진 읽기 · 빈 포트/브라우저
  openai_model.py + luna.py · scene_gen.py · guide_gen.py · auto_check.py   OpenAI 호출 (인식 · 생성 · 검수)
  fake_model.py                                 요금 없는 화면 확인용
  sheet.py · tip_crop.py · tip_clean.py · tip_shape.py · nail_ref.py   세트 찾기 · 팁 자르기 · 모양 다듬기
  scenes.py · paste.py · fingers.py · geometry.py · scene_guide.py     장면 사진 · 손가락 정보 · 팁 붙이기
  prompts_*.py · prompt_text.py                 모델에 보내는 지시문
  config.py · cost.py · report.py · images.py   설정 · 비용 기록 · 실험 보고서 · 이미지 공통

설정
  settings.yaml   모델, 구상 강도, 버튼별 품질, 포트 등 -> 여기서 고치세요
  .env            OPENAI_API_KEY=sk-...  (비밀 키만, 레포 맨 위)
  적용 순서: 실행 옵션(--model, --effort ...) > settings.yaml > .env > 기본값
"""
import argparse
import sys

from nailshot.config import COMPLEXITY, QUALITY, load_settings


def parse_args():
    ap = argparse.ArgumentParser()
    # 옵션을 안 주면 settings.yaml 값을 써요
    ap.add_argument("--port", type=int, default=None, help="settings.yaml server.port")
    ap.add_argument("--model", default=None, help="OpenAI 이미지 모델 (settings.yaml openai.model 보다 우선)")
    ap.add_argument("--effort", default=None, choices=COMPLEXITY,
                    help="그리기 전 구상 강도 = complexity (settings.yaml openai.complexity 보다 우선)")
    ap.add_argument("--hide_cost", action="store_true", help="웹 화면에 비용 숨김 (settings.yaml server.hide_cost)")
    ap.add_argument("--ref_size", type=int, default=None, help="디자인 사진 최대 크기 (settings.yaml request.design_max_size)")
    ap.add_argument("--concurrency", type=int, default=None, help="동시 요청 수 (settings.yaml request.concurrency)")
    ap.add_argument("--timeout", type=float, default=None, help="응답 대기 최대 초 (settings.yaml request.timeout_sec)")
    ap.add_argument("--fake", action="store_true", help="API 없이 화면만 확인 (요금 없음)")
    ap.add_argument("--open", action="store_true", help="서버가 켜지면 브라우저로 웹 화면을 자동으로 열어요")
    return ap.parse_args()


def main():
    a = parse_args()
    port_given = a.port is not None
    s, loaded = load_settings()
    a.settings, a.settings_loaded = s, loaded
    a.port = a.port or int(s["server"]["port"])
    a.hide_cost = a.hide_cost or bool(s["server"]["hide_cost"])
    a.ref_size = a.ref_size or int(s["request"]["design_max_size"])
    a.concurrency = a.concurrency or int(s["request"]["concurrency"])
    a.timeout = a.timeout or float(s["request"]["timeout_sec"])
    QUALITY.update({512: s["quality"]["fast"], 640: s["quality"]["normal"], 768: s["quality"]["normal"],
                    1024: s["quality"]["high"]})
    from nailshot.sheet import configure_sheet
    configure_sheet(s["sheet"])            # 세트 사진 자르기 · 세트 간격 확인 값 (settings.yaml sheet)

    if sys.gettrace() is not None or "debugpy" in sys.modules:   # VS Code 디버그(F5)로 켜면 2~3배 느려요
        print("\n  ! 디버거로 실행 중이에요 - 팁 자르기 등이 2~3배 느려져요. 실사용 · 시연은 디버거 없이 켜세요:\n"
              "    VS Code: Ctrl+F5 (디버깅 없이 실행)  /  터미널: python src/pipelines/model/nail_server.py --port 8002"
              "  /  Windows: start_server.bat\n")
    import uvicorn
    from nailshot.app import build_app
    if a.fake:
        from nailshot.fake_model import FakeModel
        model = FakeModel(a)
    else:
        from nailshot.openai_model import OpenAIModel
        model = OpenAIModel(a)
    from nailshot.launch import HOST, free_port, open_browser_when_ready
    if not port_given:                      # settings.yaml 포트가 쓰이고 있으면 다음 빈 포트 (직접 준 --port 는 그대로)
        a.port = free_port(a.port)
    if a.open:
        open_browser_when_ready(a.port)
    print(f"\n웹 화면: http://localhost:{a.port}")
    uvicorn.run(build_app(model), host=HOST, port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
