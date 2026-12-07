"""日程（Event）与重复日程批次（EventSeries）模型。

关键设计（详见 docs/architecture.md 第 5 节）：
- 允许时间重叠：时间上不加任何唯一约束，「冲突」只是提醒不是错误；
- 重复日程实例物化：整学期课表 = 每节课一条 Event，用 series_id 归组，
  支持整组撤销；不采用 RRULE 规则展开（查询简单、批量操作容易）；
- source 标记来源：manual（人工）/ agent（AI 经确认后写入），供审计与统计。
"""
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base, local_now

if TYPE_CHECKING:
    from app.models.category import Category


class EventSeries(Base):
    """一批重复日程（如「2026 秋季学期课表」的全部实例）。"""

    __tablename__ = "event_series"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(default=1, index=True)
    name: Mapped[str] = mapped_column(String(100))  # 如 "2026秋季学期课表"
    description: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(default=local_now)

    events: Mapped[list["Event"]] = relationship(back_populates="series")


class Event(Base):
    __tablename__ = "events"
    __table_args__ = (
        CheckConstraint("end_at > start_at", name="ck_events_end_after_start"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(default=1, index=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")  # 备注
    location: Mapped[str] = mapped_column(String(200), default="")  # 地点（课表导入需要）
    start_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    end_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("categories.id", ondelete="SET NULL"), nullable=True
    )
    series_id: Mapped[int | None] = mapped_column(
        ForeignKey("event_series.id", ondelete="SET NULL"), nullable=True, index=True
    )
    source: Mapped[str] = mapped_column(String(20), default="manual")  # manual | agent
    # AI 学习规划批次标记（阶段 7/8）：由 propose_study_plan / propose_reschedule 写入，
    # 值为任务名。动态重排只针对 plan_task 非空的日程——课表导入（series）和
    # 普通 AI 提议（会议等）虽同为 source=agent，但绝不会被自动顺延。
    plan_task: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=local_now)
    updated_at: Mapped[datetime] = mapped_column(default=local_now, onupdate=local_now)

    category: Mapped["Category | None"] = relationship("Category")
    series: Mapped["EventSeries | None"] = relationship(back_populates="events")
