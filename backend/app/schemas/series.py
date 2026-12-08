"""重复日程批次（课表）的提议契约。"""
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class SeriesPattern(BaseModel):
    """每周重复模式：某星期几的固定时段。"""

    title: str = Field(min_length=1, max_length=200)
    weekday: int = Field(ge=1, le=7)  # 1=周一 ... 7=周日
    start_time: str = Field(pattern=r"^\d{2}:\d{2}$")
    end_time: str = Field(pattern=r"^\d{2}:\d{2}$")
    location: str = Field(default="", max_length=200)
    weeks_parity: Literal["all", "odd", "even"] = "all"
    notes: str = Field(default="", max_length=500)


class SeriesProposePayload(BaseModel):
    """propose_series_events 的完整入参，也是 PendingChange.payload 的存储格式。"""

    series_name: str = Field(min_length=1, max_length=100)
    category_id: int | None = Field(default=None, ge=1)
    term_start: date  # 学期第一周周一
    term_end: date
    patterns: list[SeriesPattern] = Field(min_length=1, max_length=50)
    # 整天跳过的具体日期（单日停课/放假，如运动会）：模型从校历语义识别、
    # 展开算法确定性跳过；随 payload 持久化，提议试算/预览/接受三处口径一致
    exclude_dates: list[date] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def _check_range(self) -> "SeriesProposePayload":
        if self.term_end < self.term_start:
            raise ValueError("term_end 不能早于 term_start")
        span_days = (self.term_end - self.term_start).days
        if span_days > 400:
            raise ValueError("学期跨度超过 400 天，请检查日期")
        return self
