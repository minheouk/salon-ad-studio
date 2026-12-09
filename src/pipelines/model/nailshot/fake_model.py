"""--fake: API 키 없이 화면 확인용 가짜 모델."""
import time

from nailshot.images import crop_to_ratio
from nailshot.price_text import parse_prices


class FakeModel:
    """--fake: API 키 없이 화면만 확인 (장면 사진에 디자인 색을 입혀 돌려줘요, 요금 없음)."""

    def __init__(self, a):
        self.a, self.model, self.complexity, self.cost = a, "fake", None, None

    def analyze_design(self, raw_bytes, design, effort=None, tipset=False, tip_images=None):
        return design, None

    def hand_side(self, hand_id):
        return "right"

    def ref_hands(self, hand_id):
        return None

    def read_prices(self, text):
        return parse_prices(text)          # --fake: luna 대신 정규식으로 (가격 라벨, 나머지 글, 위치 규칙, 세트 수)

    def split_sheet(self, img, effort=None, expected_sets=0, known_sets=0):
        time.sleep(0.4)          # 화면 확인용: 위아래로 2세트 (세트 수를 적었으면 그만큼)
        count = expected_sets or 2
        return [{"tips": [{"x": 0.15 + 0.17 * k, "y": (n + 1) / (count + 1)} for k in range(5)],
                 "tip_length": min(0.18, 0.8 / count), "complete": True,
                 "summary_ko": f"(--fake) {n + 1}번째 세트"} for n in range(count)], {"usd": 0.0}

    def generate_scene(self, scene, design, desc="", size=None, scene_id="", analysis=None, on_partial=None, **kw):
        from PIL import Image, ImageFilter
        color = design.resize((1, 1), Image.BOX).getpixel((0, 0))
        tint = Image.blend(scene, Image.new("RGB", scene.size, color), 0.35)
        if on_partial:
            for i, r in enumerate((24, 8)):
                time.sleep(0.6); on_partial(tint.filter(ImageFilter.GaussianBlur(r)), i)
        time.sleep(0.5)
        out = tint.copy()
        d = design.copy(); d.thumbnail((scene.width // 4, scene.height // 4)); out.paste(d, (scene.width - d.width - 16, 16))
        return crop_to_ratio(out), 500, {"usd": 0.0, "image_usd": 0.0, "today": {"count": 0, "usd": 0.0, "krw": 0},
                          "nail_extend": {"length": "keep", "shape": "unknown", "ratio": 0.0}}
