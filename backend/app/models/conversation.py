"""会话与消息模型（Agent 的「记忆」）。

LLM 本身无状态：每次调用都要把完整历史重发一遍。这两张表持久化对话转录，
**包括工具调用中间步骤**（assistant 消息带 tool_calls_json、tool 消息带执行结果），
保证下一轮对话回放给模型的上下文完整连贯——模型能"记得"自己查过什么。
"""
from datetime import datetime

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base, local_now


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(default=1, index=True)
    title: Mapped[str] = mapped_column(String(100), default="")  # 取首条用户消息前 20 字
    created_at: Mapped[datetime] = mapped_column(default=local_now)
    updated_at: Mapped[datetime] = mapped_column(default=local_now, onupdate=local_now)

    messages: Mapped[list["Message"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan"
    )


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    # user=用户输入 / assistant=模型输出 / tool=工具执行结果
    role: Mapped[str] = mapped_column(String(20))
    content: Mapped[str] = mapped_column(Text, default="")
    # assistant 消息可能携带工具调用请求（OpenAI 格式原始 JSON，回放时原样还给 LLM）
    tool_calls_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    # role='tool' 时：对应的工具调用 id 与工具名（前端展示用）
    tool_call_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    tool_name: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # role='user' 时：随消息附带的图片 id 列表（JSON 数组字符串），阶段 6 多模态
    image_ids_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=local_now)

    conversation: Mapped["Conversation"] = relationship(back_populates="messages")
