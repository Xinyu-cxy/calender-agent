"""学习偏好的契约：Patch（Agent 提议/校验用）与 Read（API 响应）。"""
from pydantic import BaseModel, Field, model_validator

HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"


class BusyWindow(BaseModel):
    """每日固定占用窗口（如午休）。"""

    start: str = Field(pattern=HHMM)
    end: str = Field(pattern=HHMM)
    label: str = Field(default="", max_length=50)


class PreferencePatch(BaseModel):
    """偏好更新补丁：全部可选，只更新传入的字段（exclude_unset）。"""

    sleep_start: str | None = Field(default=None, pattern=HHMM)
    sleep_end: str | None = Field(default=None, pattern=HHMM)
    daily_max_minutes: int | None = Field(default=None, ge=30, le=1440)
    weekend_max_minutes: int | None = Field(default=None, ge=0, le=1440)
    block_min_minutes: int | None = Field(default=None, ge=15, le=240)
    block_max_minutes: int | None = Field(default=None, ge=30, le=480)
    busy_windows: list[BusyWindow] | None = None
    notes: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _check_ranges(self) -> "PreferencePatch":
        if (
            self.sleep_start is not None
            and self.sleep_end is not None
            and self.sleep_start <= self.sleep_end
        ):
            raise ValueError("sleep_start 必须晚于 sleep_end（如 23:00 与 07:00）")
        if (
            self.block_min_minutes is not None
            and self.block_max_minutes is not None
            and self.block_min_minutes > self.block_max_minutes
        ):
            raise ValueError("block_min_minutes 不能大于 block_max_minutes")
        return self


class PreferenceRead(BaseModel):
    sleep_start: str
    sleep_end: str
    daily_max_minutes: int
    weekend_max_minutes: int | None
    block_min_minutes: int
    block_max_minutes: int
    busy_windows: list[BusyWindow]
    notes: str
