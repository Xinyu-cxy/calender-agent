"""用户学习偏好与精力模型（阶段 7）。

每用户一行（user_id 唯一），首次读取时自动创建默认行。
由 Agent 通过 propose_preferences 工具修改（走 PendingChange 确认），
学习规划算法（services/planning.py）自动遵守这些偏好。

时间字段用 "HH:MM" 字符串而非 Time 类型：与 JSON payload、工具参数、
前端展示天然一致，避免序列化转换层。
"""
from datetime import datetime

from sqlalchemy import String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base, local_now


class UserPreference(Base):
    __tablename__ = "user_preferences"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(default=1, index=True, unique=True)

    # 睡眠窗口：每天 sleep_end 之前、sleep_start 之后不排学习（如 23:00 ~ 07:00）
    sleep_start: Mapped[str] = mapped_column(String(5), default="23:00")
    sleep_end: Mapped[str] = mapped_column(String(5), default="07:00")

    # 每日学习上限（分钟）；周末单独上限（None = 与平日相同）
    daily_max_minutes: Mapped[int] = mapped_column(default=240)
    weekend_max_minutes: Mapped[int | None] = mapped_column(default=None)

    # 单个学习块的时长范围（需求：拆成 1~2 小时的学习块）
    block_min_minutes: Mapped[int] = mapped_column(default=45)
    block_max_minutes: Mapped[int] = mapped_column(default=120)

    # 每日固定占用窗口（午休等）：[{"start":"12:00","end":"14:00","label":"午休"}]
    busy_windows_json: Mapped[str] = mapped_column(Text, default="[]")

    # 其他自然语言偏好（给模型参考，不参与算法）
    notes: Mapped[str] = mapped_column(Text, default="")

    created_at: Mapped[datetime] = mapped_column(default=local_now)
    updated_at: Mapped[datetime] = mapped_column(default=local_now, onupdate=local_now)
