"""待办事项（Todo）模型。

按用户反馈（2026-12-05）精简：不设优先级、不挂分类——
待办是轻量的「要做的事」，结构化排期交给阶段 7 的 AI 规划。
status 用字符串而非数据库枚举：取值约束放在 Pydantic schema 层（Literal），
SQLite 对枚举支持弱，且加新取值无需数据库迁移。
"""
from datetime import datetime

from sqlalchemy import String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base, local_now


class Todo(Base):
    __tablename__ = "todos"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(default=1, index=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    due_at: Mapped[datetime | None] = mapped_column(default=None, index=True)  # 截止日期 DDL
    status: Mapped[str] = mapped_column(String(10), default="pending", index=True)  # pending | done
    estimate_minutes: Mapped[int | None] = mapped_column(default=None)  # 预估耗时（阶段 7 排期用）
    source: Mapped[str] = mapped_column(String(20), default="manual")  # manual | agent
    created_at: Mapped[datetime] = mapped_column(default=local_now)
    updated_at: Mapped[datetime] = mapped_column(default=local_now, onupdate=local_now)
