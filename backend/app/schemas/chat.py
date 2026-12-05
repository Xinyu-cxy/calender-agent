"""聊天/Agent 相关的 API 契约。"""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ChatRequest(BaseModel):
    conversation_id: int | None = None  # 为空 = 新建会话
    message: str = Field(min_length=1, max_length=4000)


class ConversationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    created_at: datetime
    updated_at: datetime


class MessageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    role: Literal["user", "assistant", "tool"]
    content: str
    tool_calls_json: str | None  # assistant 消息的工具调用（前端解析出工具名做展示）
    tool_name: str | None
    created_at: datetime
