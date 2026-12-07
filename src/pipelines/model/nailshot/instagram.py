"""최종 이미지로 인스타그램 게시글 · 해시태그 쓰기 (POST /api/instagram_post).
게시 자체는 하지 않아요 (게시는 서비스 백엔드 담당). 여기서는 글만 만들어 돌려줘요."""
import base64
import io
import json
import re
import time
from datetime import datetime, timedelta, timezone

from nailshot.tracing import share_post

KST = timezone(timedelta(hours=9))
POST_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["caption", "hashtags"],
               "properties": {"caption": {"type": "string"},
                              "hashtags": {"type": "array", "items": {"type": "string"}}}}
BOOKING_KO = "📍 예약 방법 📍\n희망 날짜와 원하시는 디자인 캡처본을 함께 보내 주세요."


def post_instructions(month):
    return (
        "당신은 네일샵 인스타그램 콘텐츠 작성자입니다. 최종 선택된 이미지를 모두 보고, 이미지마다 번호가 있는 "
        "감성적인 제목(짧은 영어 제목), 짧은 소개, '추천:' 실제 보이는 컬러·무늬·장식·마감, "
        "'느낌:' 디자인 분위기를 작성하세요. 모든 소개 뒤에는 예약 CTA를 한 번만 두고, "
        "결과는 일반 텍스트로만 작성하세요. Markdown 서식은 사용하지 마세요. 특히 제목 앞뒤의 ** 또는 *, "
        "밑줄 서식, 제목용 #, 인라인 코드용 백틱, 코드 블록, 인용문, Markdown 링크를 넣지 마세요. "
        "예: '1. Olive Martini 🍸'처럼 별표 없이 제목을 씁니다. "
        "'📍 예약 방법 📍' 다음에 희망 날짜와 디자인 캡처본을 보내 달라는 문장을 넣으세요. "
        "제공된 매장명, 인스타그램 ID, 영업시간, 예약 링크만 알맞은 이모지와 함께 정확히 반영하세요. "
        "입력받지 않은 정보, 가격, 할인, 시술 효과, 예약 가능 여부는 만들지 마세요. "
        f"한국 기준 현재 시점은 {month}입니다. 해시태그 18~25개에 해당 월 태그, 실제 보이는 디자인·계절 태그, "
        "일반 네일 태그와 nailart/nails/knail을 섞으세요. 지역 태그는 만들지 마세요. 중복 없이 반환하세요.")


def shop_profile(brand="", instagram_id="", business_hours="", booking_link=""):
    """입력한 매장 정보만 줄로 (빈 칸은 빼요)"""
    fields = (("매장명", brand.strip()), ("인스타그램 ID", instagram_id.strip().lstrip("@")),
              ("영업시간", business_hours.strip()), ("예약 링크", booking_link.strip()))
    return [f"{name}: @{value}" if name == "인스타그램 ID" else f"{name}: {value}"
            for name, value in fields if value]


def image_parts(images):
    """최종 이미지들 -> Responses API 입력 (번호 글 + 이미지)"""
    parts = []
    for i, im in enumerate(images, 1):
        im = im.copy()
        im.thumbnail((1024, 1024))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=86)
        parts += [{"type": "input_text", "text": f"최종 이미지 {i} (게시글 {i}번 소개에 해당)"},
                  {"type": "input_image", "image_url": "data:image/jpeg;base64," +
                   base64.b64encode(buf.getvalue()).decode(), "detail": "high"}]
    return parts


def clean_hashtags(tags):
    """'#' 하나로 시작 · 공백 없음 · 중복 없음"""
    out = []
    for tag in tags or []:
        clean = "#" + str(tag).strip().lstrip("#").replace(" ", "")
        if clean != "#" and clean not in out:
            out.append(clean)
    return out


def clean_caption(caption):
    """모델이 서식 기호를 반환해도 게시물 초안에는 일반 텍스트만 남겨요."""
    text = str(caption or "").strip()
    text = re.sub(r"(?m)^\s{0,3}#{1,6}\s+", "", text)  # Markdown 제목
    text = re.sub(r"(?<!\w)(?:\*{1,2}|_{1,2})(?=\S)|(?<=\S)(?:\*{1,2}|_{1,2})(?!\w)", "", text)
    text = re.sub(r"`{1,3}", "", text)                 # 인라인 코드 / 코드 블록
    text = re.sub(r"(?m)^\s*>\s?", "", text)          # Markdown 인용문
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1 (\2)", text)
    return text


def fake_post(n_images, profile, now):
    """--fake: 모델 없이 모양만 같은 게시글"""
    sections = [f"{i}. 💅 이달의 네일 디자인 (Monthly Nail Design)\n"
                "최종 이미지를 확인하고 나만의 네일 무드를 골라보세요.\n"
                "추천: 이미지에 어울리는 컬러와 포인트를 확인해 보세요.\n"
                "느낌: 취향에 맞는 분위기를 손끝으로 완성해 보세요." for i in range(1, n_images + 1)]
    caption = "\n\n".join(sections + [BOOKING_KO])
    if profile:
        caption += "\n\n" + "\n".join(profile)
    return {"caption": caption, "hashtags": ["#이달의네일", f"#{now.month}월네일", f"#{now.month}월이달의아트",
                                             "#네일아트", "#nailart", "#nails", "#knail"], "preview": True}


def _record_cost(model, response, text_model, started):
    """비용 기록 -> 사용량 dict (실패하면 빈 dict)"""
    try:
        usage = model.cost.text_cost(getattr(response, "usage", None), text_model)
        usage["seconds"] = round(time.time() - started, 1)
        model.cost.record_analysis_only(usage, "(인스타 게시물)", label="(최종 이미지 게시물 작성)")
        return usage
    except Exception as e:
        print(f"  ! 게시물 작성 비용 기록 실패 (게시물은 정상): {type(e).__name__}: {e}")
        return {}


def write_post(model, images, profile, fake=False):
    """최종 이미지(RGB 사진 목록) + 매장 정보 줄 -> {caption, hashtags, preview}"""
    now = datetime.now(KST)
    if fake:
        return fake_post(len(images), profile, now)
    da = model.a.settings["design_analysis"]
    content = [{"type": "input_text", "text": f"최종 이미지 {len(images)}장입니다.\n매장 정보:\n" +
                ("\n".join(profile) if profile else "제공된 매장 정보 없음")}] + image_parts(images)
    kw = {"model": da["model"], "instructions": post_instructions(f"{now.year}년 {now.month}월"),
          "max_output_tokens": 3000, "input": [{"role": "user", "content": content}],
          "text": {"format": {"type": "json_schema", "name": "instagram_post", "schema": POST_SCHEMA, "strict": True}}}
    started = time.time()
    response = model._responses(kw, da["model"], da.get("reasoning_effort") or "low")
    result = json.loads(response.output_text)
    usage = _record_cost(model, response, da["model"], started)
    post = {"caption": clean_caption(result.get("caption")),
            "hashtags": clean_hashtags(result.get("hashtags")), "preview": False}
    share_post(profile, len(images), post, da["model"], usage, usage.get("seconds"))
    return post
