"""모델 설정(settings.yaml)을 읽어 모델을 한 번 준비한다. 서버를 켤 때 부른다."""

from types import SimpleNamespace

from src.pipelines.serving.api import model_path  # noqa: F401  아래 모델 코드를 불러오려면 먼저 실행돼야 한다.

from nailshot.config import QUALITY, load_settings
from nailshot.openai_model import OpenAIModel
from nailshot.scenes import list_scenes


def model_options() -> SimpleNamespace:
    settings, loaded = load_settings()
    # 고객 사진과 결과를 디스크에 남기지 않는다. 서빙은 메모리에서만 처리한다.
    settings["debug"]["save_images"] = False
    return SimpleNamespace(
        settings=settings,
        settings_loaded=loaded,
        model=None,
        effort=None,
        ref_size=int(settings["request"]["design_max_size"]),
        concurrency=int(settings["request"]["concurrency"]),
        timeout=float(settings["request"]["timeout_sec"]),
    )


def apply_quality(quality: dict[str, str]) -> None:
    """settings.yaml의 품질 이름을 모델이 쓰는 크기별 품질표에 적는다."""
    QUALITY.update({512: quality["fast"], 640: quality["normal"], 768: quality["normal"], 1024: quality["high"]})


def load_model() -> OpenAIModel:
    options = model_options()
    apply_quality(options.settings["quality"])
    model = OpenAIModel(options)
    if not list_scenes():
        raise SystemExit("장면 사진이 없습니다. data/nailshot/nailhand(팀 VM은 /opt/shared/data)를 확인하세요.")
    return model
