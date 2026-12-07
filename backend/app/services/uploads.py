"""图片上传服务：白名单校验、大小限制、uuid 重命名落盘、元数据入库。"""
import uuid
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import BadRequestError, NotFoundError
from app.models import Upload

# MIME -> 存储扩展名（白名单外的类型直接拒绝；阶段 7 起支持 PDF 作业文档）
ALLOWED_IMAGE_TYPES = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "application/pdf": ".pdf",
}

# DashScope 对 base64 图片有 ~10MB 限制，留出编码膨胀余量
MAX_UPLOAD_BYTES = 8 * 1024 * 1024


def _uploads_dir() -> Path:
    directory = Path(get_settings().uploads_dir)
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def save_upload(db: Session, *, filename: str, content_type: str, data: bytes) -> Upload:
    ext = ALLOWED_IMAGE_TYPES.get(content_type)
    if ext is None:
        raise BadRequestError(
            f"不支持的文件类型 {content_type or '未知'}，仅支持 PNG/JPEG/WebP/GIF 图片与 PDF"
        )
    if not data:
        raise BadRequestError("文件内容为空")
    if len(data) > MAX_UPLOAD_BYTES:
        raise BadRequestError(f"图片超过 {MAX_UPLOAD_BYTES // 1024 // 1024}MB 限制")

    # uuid 重命名：不信任客户端文件名（防路径穿越、防覆盖）
    path = _uploads_dir() / f"{uuid.uuid4().hex}{ext}"
    path.write_bytes(data)

    upload = Upload(
        filename=filename[:255] or "image",
        content_type=content_type,
        size_bytes=len(data),
        path=str(path),
    )
    db.add(upload)
    db.commit()
    db.refresh(upload)
    return upload


def get_upload(db: Session, upload_id: int) -> Upload:
    upload = db.get(Upload, upload_id)
    if upload is None:
        raise NotFoundError(f"图片 {upload_id} 不存在")
    return upload


def get_upload_or_none(db: Session, upload_id: int) -> Upload | None:
    return db.get(Upload, upload_id)
