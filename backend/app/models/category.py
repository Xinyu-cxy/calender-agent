"""分类模型：日程的颜色标签。

分类不预置（种子数据不建分类），由用户在创建事件时按需新建（名称 + 颜色）。
按用户反馈（2026-12-05）去掉 icon 字段：颜色是分类的唯一视觉标识。
"""
from datetime import datetime

from sqlalchemy import String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base, local_now


class Category(Base):
    __tablename__ = "categories"
    __table_args__ = (
        # 同一用户下分类名唯一（user_id 当前恒为 1，等价于全局唯一）
        UniqueConstraint("user_id", "name", name="uq_categories_user_name"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(default=1, index=True)  # 多用户预留
    name: Mapped[str] = mapped_column(String(50))
    color: Mapped[str] = mapped_column(String(20), default="#3b82f6")  # 十六进制色值
    created_at: Mapped[datetime] = mapped_column(default=local_now)
    updated_at: Mapped[datetime] = mapped_column(default=local_now, onupdate=local_now)
