"""웹 서버 (FastAPI): 배너 화면 web/banner.html 과 그 화면이 부르는 API.

  정보   GET  /api/health · /api/usage · /api/scenes
  생성   POST /api/banner_stream                    (팁 세트 나누기 -> 세트마다 장면 사진, SSE)
  수정   POST /api/recommend_scene · /api/edit      (nailshot/result_edit.py)
  게시물 POST /api/instagram_post                   (nailshot/instagram.py)
"""
import io
import os
from types import SimpleNamespace
from typing import Literal, Optional

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

import api_schema as S
from nailshot import instagram, result_edit
from nailshot.banner import BannerJob
from nailshot.config import NO_CACHE, TIP_DIR_KO, WEB, UserError
from nailshot.fake_model import FakeModel
from nailshot.fingers import finger_ko
from nailshot.price_text import repeat_price_for_all
from nailshot.scenes import list_scenes
from nailshot.uploads import read_design, read_designs, read_images_loose


def _err(status, detail, code, errors=None):
    """오류 형식 통일: {detail, code}"""
    body = {"detail": detail, "code": code}
    if errors is not None:
        body["errors"] = errors
    return JSONResponse(body, status_code=status, headers={"Cache-Control": "no-store"})


def _add_error_handlers(app):
    @app.exception_handler(UserError)
    def _user_error(request: Request, e: UserError):
        print(f"요청 실패 [{e.code}]: {e.msg}")
        return _err(e.status, e.msg, e.code)

    @app.exception_handler(RequestValidationError)
    def _validation(request: Request, e: RequestValidationError):
        items = [{"field": ".".join(str(x) for x in er.get("loc", [])[1:]) or "body", "message": er.get("msg", "")}
                 for er in e.errors()]
        names = ", ".join(i["field"] for i in items)
        return _err(422, f"요청 형식이 올바르지 않아요: {names}", "INVALID_REQUEST", items)

    @app.exception_handler(StarletteHTTPException)
    def _http(request: Request, e: StarletteHTTPException):
        return _err(e.status_code, str(e.detail), UserError.DEFAULT_CODES.get(e.status_code, "INTERNAL_ERROR"))

    @app.exception_handler(Exception)
    def _internal(request: Request, e: Exception):
        print("서버 오류:", repr(e))
        return _err(500, f"서버 오류가 났어요: {type(e).__name__}", "INTERNAL_ERROR")


def make_design_out(model, show_cost):
    def design_out(an):
        if not an:
            return None
        side = model.hand_side(an.get("suggested_hand") or "")
        return S.DesignInfo(summary_ko=an.get("summary_ko", ""), has_nails=bool(an.get("has_nails")),
                            confidence=max(0.0, min(1.0, float(an.get("confidence") or 0))),
                            accent_nails=an.get("accent_nails") or "", model=an.get("model", ""),
                            cached_result=bool(an.get("cached_result")),
                            usd=an.get("usd") if show_cost else None,
                            suggested_hand=an.get("suggested_hand"), hand_reason_ko=an.get("hand_reason_ko") or "",
                            nail_length=an.get("nail_length") or "", nail_shape=an.get("nail_shape") or "",
                            reasoning_effort=an.get("reasoning_effort") or "",
                            scene_ko=an.get("scene_ko") or "",
                            hand_side=side if an.get("suggested_hand") else "",
                            fingers_ko=finger_ko(an, side))
    return design_out


def make_encoder(settings):
    def encode_result(img):
        buf = io.BytesIO()
        if str(settings["server"]["result_format"]).lower() == "jpeg":
            img.save(buf, "JPEG", quality=95, subsampling=0)
            return buf.getvalue(), "image/jpeg"
        img.save(buf, "PNG")
        return buf.getvalue(), "image/png"
    return encode_result


def user_tip_dir(split, tip_dir):
    """사용자가 정한 손톱 끝 방향 (위 / 아래): 팁 축을 세로로 돌리고 세트 번호를 매긴 다음 적용해요"""
    user_dir = tip_dir if split and tip_dir in TIP_DIR_KO else ""
    if user_dir:
        print(f"  [손톱 끝 방향] 사용자 지정: {TIP_DIR_KO[user_dir]} -> 회전 보정 · 세트 번호 다음에 적용해요"
              + (" (세트마다 상하 거울 뒤집기)" if user_dir == "down" else "") + " - AI 위/아래 판단 안 씀")
    return user_dir


def new_app(docs):
    return FastAPI(
        title="NailShot AI API", version=S.API_VERSION,
        description="네일 팁 세트 사진 -> 장면 사진(nailhand)에 그 디자인을 입힌 결과.\n\n"
                    "팀 API 명세는 구글 시트 기준이에요 · 오류는 항상 {detail, code} 형식이에요.",
        docs_url="/docs" if docs else None, redoc_url="/redoc" if docs else None,
        openapi_url="/openapi.json" if docs else None)


def usage_info(model, show_cost):
    if not show_cost:
        raise UserError(404, "Not Found", "NOT_FOUND")
    if model.cost is None:
        z = {"count": 0, "usd": 0.0, "krw": 0}
        return S.UsageResponse(today=z, total=z, usd_krw=None, model=model.model, complexity=None)
    return S.UsageResponse(**model.cost.summary(), model=model.model, complexity=model.complexity)


def read_prices(model, desc):
    """추가 요청에 적은 가격 -> luna 가 라벨로 (나머지 글만 배경 · 음료에) -> (가격, 나머지 글, 위치 규칙, 세트 수)"""
    prices, rest, rules, expected_sets = model.read_prices(desc)
    if prices:
        print(f"  가격 {len(prices)}개: {', '.join(prices)}" + (f" / 나머지 요청: {rest}" if rest else ""))
    if prices or rules or expected_sets:
        print(f"  가격 위치 규칙 {len(rules)}개" + (f", 프롬프트 세트 수 {expected_sets}개" if expected_sets else ""))
    return prices, rest, rules, expected_sets


def banner_request(model, items, form):
    """배너 요청 하나의 설정 (BannerJob.req). 가격 · 세트 수를 적으면 세트 나누기가 자동으로 켜져요."""
    prices, desc, rules, expected_sets = read_prices(model, form["desc"])
    split = form["split_sets"] == "on" or bool(prices or rules or expected_sets)
    return {"items": items, "desc": desc, "prices": prices, "price_rules": rules, "expected_sets": expected_sets,
            "brand": form["brand"].strip(),
            "repeat_price_for_all": repeat_price_for_all(prices, rules, form["desc"]),
            "level": S.QUALITY_TO_LEVEL[form["quality"] or "normal"], "effort": form["analysis_effort"],
            "length": form["nail_length"], "shape": form["nail_shape"], "split": split,
            "user_dir": user_tip_dir(split, form["tip_dir"])}


def image_response(ctx, img, headers=None):
    data, mime = ctx.encode_result(img)
    return Response(data, media_type=mime, headers={"Cache-Control": "no-store", **(headers or {})})


def _add_info_routes(app, ctx):
    model, settings, ERR = ctx.model, ctx.settings, ctx.ERR

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(os.path.join(WEB, "banner.html"), headers=NO_CACHE)   # 화면 고치면 바로 반영

    @app.get("/api/health", response_model=S.HealthResponse, tags=["정보"], summary="서버 상태와 설정")
    def health():
        da = settings["design_analysis"]
        return S.HealthResponse(model=model.model, complexity=model.complexity,
                                analysis_model=None if ctx.fake else da["model"], fake=ctx.fake,
                                show_cost=ctx.show_cost, max_designs=settings["banner"]["max_designs"],
                                scene_count=len(list_scenes()), max_sets=settings["sheet"]["max_sets"],
                                analysis_effort=da["reasoning_effort"])

    @app.get("/api/usage", response_model=S.UsageResponse, tags=["정보"], summary="오늘/전체 사용량과 비용",
             responses={404: {**ERR, "description": "비용 숨김(server.hide_cost) 상태"}})
    def usage():
        return usage_info(model, ctx.show_cost)

    @app.get("/api/scenes", tags=["손 사진"], summary="장면 사진(nailhand) 목록")
    def scenes():
        return list_scenes()


def _add_edit_routes(app, ctx):
    model = ctx.model

    @app.post("/api/recommend_scene", tags=["수정"], summary="다른 장면 템플릿으로 네일 결과 추가 생성")
    def recommend_scene(image: UploadFile = File(..., description="세트로 나눈 네일 팁 이미지"),
                        tip_images: list[UploadFile] = File(default=[], description="세트에서 하나씩 잘라낸 원본 팁 "
                                                                                    "이미지 (같은 이름으로 반복)"),
                        current_scene_id: str = Form("", max_length=300),
                        template_id: str = Form("", max_length=300),
                        used_scene_ids: str = Form("[]", max_length=12000),
                        desc: str = Form("", max_length=300),
                        quality: S.Quality = Form("normal"),
                        analysis_effort: S.Effort = Form(""),
                        nail_length: S.NailLength = Form("auto"),
                        nail_shape: S.NailShape = Form("auto")):
        raw, design = read_design(image, model.a.ref_size)
        tips = read_images_loose(tip_images, result_edit.MAX_TIPS)
        form = {"current_scene_id": current_scene_id, "template_id": template_id, "used_scene_ids": used_scene_ids,
                "desc": desc, "quality": quality, "analysis_effort": analysis_effort,
                "nail_length": nail_length, "nail_shape": nail_shape}
        out, headers = result_edit.recommend_scene(model, raw, design, tips, form)
        return image_response(ctx, out, headers)

    @app.post("/api/edit", tags=["수정"], summary="생성 결과 이미지 프롬프트 수정")
    def edit_result(image: UploadFile = File(..., description="현재 결과 이미지"),
                    prompt: str = Form(..., min_length=1, max_length=2000, description="이미지 수정 요청")):
        _, current = read_design(image, model.a.ref_size)
        return image_response(ctx, result_edit.edit_image(model, current, prompt, fake=ctx.fake))

    @app.post("/api/instagram_post", tags=["게시물"], summary="최종 이미지들을 참고해 인스타그램 게시글·해시태그 작성",
              response_model=S.InstagramPostResponse)
    def instagram_post(images: list[UploadFile] = File(..., description="사용자가 최종 선택한 결과 이미지들 "
                                                                        "(같은 이름 images 로 반복)"),
                       brand: str = Form("", max_length=30),
                       instagram_id: str = Form("", max_length=40),
                       business_hours: str = Form("", max_length=100),
                       booking_link: str = Form("", max_length=200)):
        max_images = max(1, int(ctx.settings["sheet"]["max_sets"]))
        if not 1 <= len(images) <= max_images:
            raise UserError(422, f"최종 이미지는 1~{max_images}장으로 작성해 주세요.", "INVALID_REQUEST")
        pics = [read_design(f, model.a.ref_size)[1] for f in images]
        profile = instagram.shop_profile(brand, instagram_id, business_hours, booking_link)
        return instagram.write_post(model, pics, profile, fake=ctx.fake)


def _add_banner_route(app, ctx):
    model, ERR = ctx.model, ctx.ERR

    @app.post("/api/banner_stream", tags=["배너"], summary="네일 사진 -> 장면 사진에 입히기 (SSE)",
              description="응답은 text/event-stream. split_sets=on 이면 먼저 sets_stage · sets (· price_sheet), "
                          "이어서 결과마다 item(0부터)이 붙은 item_stage -> item_design -> item_partial -> item_banner. "
                          "실패한 결과는 item_error 로 끝나고 나머지는 계속돼요. 모두 끝나면 done. "
                          "브라우저가 연결을 끊으면(새로 만들기 · 창 닫기) 남은 생성을 멈춰요. "
                          "입력 확인 오류는 일반 JSON 오류로 바로 응답해요.",
              responses={200: {"content": {"text/event-stream": {}}}, 400: ERR, 413: ERR, 422: ERR})
    def banner_stream(
            request: Request,
            designs: list[UploadFile] = File(..., description="네일 사진 (같은 이름 designs 로 여러 번)"),
            brand: str = Form("", max_length=30, description="가격표에 표시할 매장명"),
            quality: Optional[S.Quality] = Form(None, description="품질: fast | normal | high. 기본 normal"),
            desc: str = Form("", max_length=300, description="추가 요청(선택). 가격(예: 6.5만) · 세트 수(예: 총 10세트) · "
                                                             "위치별 가격(예: 왼쪽 열 3만원)을 적으면 세트마다 가격표"),
            analysis_effort: S.Effort = Form("", description="디자인 인식 Reasoning effort. 빈 값 = settings.yaml"),
            nail_length: S.NailLength = Form("auto", description="손톱 길이: auto | keep | medium | long | extra_long"),
            nail_shape: S.NailShape = Form("auto", description="손톱 모양: auto | almond | oval | round | square | "
                                                               "squoval | coffin | stiletto"),
            split_sets: Literal["", "on", "off"] = Form("", description="on = 사진 1장의 팁 세트마다 1장씩. 빈 값 = off"),
            tip_dir: Literal["", "auto", "up", "down"] = Form("", description="세트 나누기에서 손톱 끝이 향하는 쪽: "
                                                                              "up | down. 빈 값 / auto = AI 가 판단")):
        form = {"desc": desc, "brand": brand, "quality": quality, "analysis_effort": analysis_effort,
                "nail_length": nail_length, "nail_shape": nail_shape, "split_sets": split_sets, "tip_dir": tip_dir}
        items = read_designs(designs, ctx.settings["banner"]["max_designs"], model.a.ref_size)
        job = BannerJob(model, banner_request(model, items, form), ctx.encode_result, ctx.design_out, ctx.show_cost)
        job.start()
        return StreamingResponse(job.events(request), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


def build_app(model):
    settings = model.a.settings
    show_cost = not model.a.hide_cost
    ctx = SimpleNamespace(model=model, settings=settings, show_cost=show_cost, fake=isinstance(model, FakeModel),
                          design_out=make_design_out(model, show_cost), encode_result=make_encoder(settings),
                          ERR={"model": S.ErrorResponse})
    app = new_app(bool(settings["server"]["api_docs"]))
    _add_error_handlers(app)
    _add_info_routes(app, ctx)
    _add_edit_routes(app, ctx)
    _add_banner_route(app, ctx)
    return app
