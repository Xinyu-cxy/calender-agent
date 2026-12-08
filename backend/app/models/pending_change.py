"""PendingChange：待用户确认的 AI 变更（Human-in-the-loop 的数据基石 ⭐）。

核心原则（docs/architecture.md 6.3 节）：Agent 发起的任何写操作都先落到这张表
（status=pending），在 UI 上呈现为虚线预览；用户点「接受」后才真正写入
Event/Todo。接受的同时记录 before_snapshot / applied_entity_id，支持一键撤销。

状态机：
    pending ──accept──→ accepted ──undo──→ undone
       └─────reject───→ rejected
"""
from datetime import datetime

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base, local_now


class PendingChange(Base):
    __tablename__ = "pending_changes"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(default=1, index=True)
    # 来源会话（哪个对话产生的提议）；会话删除后置空（SET NULL），不影响变更本身
    conversation_id: Mapped[int | None] = mapped_column(
        ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # 触发本批变更的用户消息，用于按单条消息聚合与撤销
    source_message_id: Mapped[int | None] = mapped_column(
        ForeignKey("messages.id", ondelete="SET NULL"), nullable=True, index=True
    )
    entity_type: Mapped[str] = mapped_column(String(20))  # event | todo
    operation: Mapped[str] = mapped_column(String(10), index=True)  # create | update | delete
    entity_id: Mapped[int | None] = mapped_column(nullable=True)  # update/delete 的目标实体 id

    # 提议内容（JSON 文本）：create=完整字段; update=要修改的字段; delete={}
    payload: Mapped[str] = mapped_column(Text, default="{}")
    # accept 时写入：应用前的目标快照（JSON），是 undo 的数据基础
    before_snapshot: Mapped[str | None] = mapped_column(Text, nullable=True)
    # accept create 时写入：新实体的 id（undo 时据此删除）
    applied_entity_id: Mapped[int | None] = mapped_column(nullable=True)

    status: Mapped[str] = mapped_column(String(10), default="pending", index=True)
    created_at: Mapped[datetime] = mapped_column(default=local_now)
    updated_at: Mapped[datetime] = mapped_column(default=local_now, onupdate=local_now)
    resolved_at: Mapped[datetime | None] = mapped_column(default=None)  # accept/reject 时刻
