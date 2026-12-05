"""待办的 Pydantic 契约（API 出入参）。

status 用 Literal 约束取值：非法值直接被 Pydantic 拒绝（422），不会流入数据库。
按用户反馈（2026-12-05）不设优先级/分类字段。
"""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import LocalDatetime

TodoStatus = Literal["pending", "done"]


class TodoCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=5000)
    due_at: LocalDatetime | None = None
    estimate_minutes: int | None = Field(default=None, ge=1)


class TodoUpdate(BaseModel):
    """PATCH 语义：显式传 null 表示清空（如去掉 DDL），没传表示不改。"""

    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    due_at: LocalDatetime | None = None
    status: TodoStatus | None = None
    estimate_minutes: int | None = Field(default=None, ge=1)


class TodoRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    description: str
    due_at: datetime | None
    status: str
    estimate_minutes: int | None
    source: str
    created_at: datetime
    updated_at: datetime
