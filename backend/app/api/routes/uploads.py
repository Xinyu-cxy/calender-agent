"""图片上传路由：POST 上传（multipart），GET 回显（前端缩略图/预览）。"""
from fastapi import APIRouter, Depends, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.upload import UploadRead
from app.services import uploads as uploads_service

router = APIRouter(prefix="/api/uploads", tags=["uploads"])


@router.post("", response_model=UploadRead, status_code=201)
def upload_image(file: UploadFile, db: Session = Depends(get_db)):
    data = file.file.read()
    return uploads_service.save_upload(
        db, filename=file.filename or "image", content_type=file.content_type or "", data=data
    )


@router.get("/{upload_id}")
def get_upload_image(upload_id: int, db: Session = Depends(get_db)):
    upload = uploads_service.get_upload(db, upload_id)
    return FileResponse(upload.path, media_type=upload.content_type)
