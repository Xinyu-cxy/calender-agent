"""日程的 Pydantic 契约（API 出入参）。"""
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.category import CategoryRead
from app.schemas.common import LocalDatetime


class EventCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    start_at: LocalDatetime
    end_at: LocalDatetime
    description: str = Field(default="", max_length=5000)
    location: str = Field(default="", max_length=200)
    # ge=1：自增 id 从 1 起，0 不是合法引用（LLM 爱拿 0 当"无"，见 changes._clean_fk_id）
    category_id: int | None = Field(default=None, ge=1)
    series_id: int | None = Field(default=None, ge=1)
    plan_task: str | None = Field(default=None, max_length=200)  # AI 学习规划批次标记

    @model_validator(mode="after")
    def _check_time_range(self) -> "EventCreate":
        if self.end_at <= self.start_at:
            raise ValueError("end_at 必须晚于 start_at")
        return self


class EventUpdate(BaseModel):
    """PATCH 语义。start/end 的跨字段校验需要「合并后的完整值」，
    放在 service 层做（schema 只能看到本次传了什么）。"""

    title: str | None = Field(default=None, min_length=1, max_length=200)
    start_at: LocalDatetime | None = None
    end_at: LocalDatetime | None = None
    description: str | None = Field(default=None, max_length=5000)
    location: str | None = Field(default=None, max_length=200)
    category_id: int | None = Field(default=None, ge=1)
    series_id: int | None = Field(default=None, ge=1)
    plan_task: str | None = Field(default=None, max_length=200)


class EventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    description: str
    location: str
    start_at: datetime
    end_at: datetime
    category_id: int | None
    series_id: int | None
    source: str
    plan_task: str | None = None
    created_at: datetime
    updated_at: datetime
    category: CategoryRead | None = None  # 嵌套分类，前端省去二次请求
