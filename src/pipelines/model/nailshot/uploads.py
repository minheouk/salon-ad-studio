"""올린 사진 읽기: 크기 · 형식 확인 후 RGB 로 (위치정보 등 EXIF 는 버려요)."""
import io

from PIL import Image, ImageOps

from nailshot.config import MAX_UPLOAD, UserError


def read_design(design, ref_size):
    """UploadFile -> (원본 바이트, ref_size 안으로 줄인 RGB 사진)"""
    raw = design.file.read(MAX_UPLOAD + 1)
    if len(raw) > MAX_UPLOAD:
        raise UserError(413, "디자인 사진은 10MB 이하로 올려 주세요", "FILE_TOO_LARGE")
    try:
        im = Image.open(io.BytesIO(raw))
        if im.format not in ("JPEG", "PNG", "WEBP"):
            raise ValueError(im.format)
        d = ImageOps.exif_transpose(im).convert("RGB")
    except Exception:
        raise UserError(400, "이미지 파일(JPG, PNG, WebP)만 올릴 수 있어요", "INVALID_IMAGE")
    d.thumbnail((ref_size, ref_size))
    return raw, d


def read_designs(designs, max_designs, ref_size):
    if not 1 <= len(designs) <= max_designs:
        raise UserError(422, f"네일 사진은 1~{max_designs}장 올려 주세요 (지금 {len(designs)}장)", "INVALID_REQUEST")
    items = []
    for i, f in enumerate(designs):
        try:
            items.append(read_design(f, ref_size))
        except UserError as e:
            raise UserError(e.status, f"{i + 1}번째 사진: {e.msg}", e.code)
    return items


def read_images_loose(uploads, limit):
    """여러 장을 읽되 못 읽는 파일은 건너뛰어요 (최대 limit 장) -> [RGB 사진]"""
    out = []
    for f in uploads[:limit]:
        try:
            with Image.open(f.file) as opened:
                out.append(ImageOps.exif_transpose(opened).convert("RGB"))
        except Exception:
            continue
    return out
