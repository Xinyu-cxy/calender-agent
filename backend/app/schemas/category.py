"""分类的 Pydantic 契约（API 出入参）。"""
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

HEX_COLOR = r"^#[0-9a-fA-F]{6}$"


class CategoryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    color: str = Field(default="#3b82f6", pattern=HEX_COLOR)


class CategoryUpdate(BaseModel):
    """PATCH 语义：全部字段可选，只更新传了的字段（exclude_unset）。"""

    name: str | None = Field(default=None, min_length=1, max_length=50)
    color: str | None = Field(default=None, pattern=HEX_COLOR)


class CategoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)  # 支持直接从 ORM 对象序列化

    id: int
    name: str
    color: str
    created_at: datetime
    updated_at: datetime
