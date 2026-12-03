"""--fake: API 키 없이 화면 확인용 가짜 모델."""
import time

from nailshot.images import crop_to_ratio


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
        return [], str(text or "").strip()          # --fake: luna 가 없어서 가격표는 만들지 않아요

    def split_sheet(self, img, effort=None):
        time.sleep(0.4)          # 화면 확인용: 위아래로 2세트
        return [{"tips": [{"x": 0.15 + 0.17 * k, "y": y} for k in range(5)], "tip_length": 0.18, "complete": True,
                 "summary_ko": f"(--fake) {n}번째 세트"} for n, y in ((1, 0.3), (2, 0.7))], {"usd": 0.0}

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
