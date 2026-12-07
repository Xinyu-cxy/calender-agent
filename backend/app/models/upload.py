"""上传文件（图片）元数据。

文件本体存 uploads_dir（默认 data/uploads/，Docker 中位于数据卷内），
数据库只存元数据与路径。文件名用 uuid 重命名（防路径穿越/覆盖），
原始文件名仅用于展示。
"""
from datetime import datetime

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base, local_now


class Upload(Base):
    __tablename__ = "uploads"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(default=1, index=True)
    filename: Mapped[str] = mapped_column(String(255))  # 原始文件名（仅展示）
    content_type: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(default=0)
    path: Mapped[str] = mapped_column(String(500))  # 服务端存储路径
    created_at: Mapped[datetime] = mapped_column(default=local_now)
