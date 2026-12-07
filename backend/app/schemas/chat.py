"""聊天/Agent 相关的 API 契约。"""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ChatRequest(BaseModel):
    conversation_id: int | None = None  # 为空 = 新建会话
    message: str = Field(min_length=1, max_length=4000)
    # 附带的已上传图片 id（先经 POST /api/uploads 上传），Agent 用 analyze_image 工具读取
    image_ids: list[int] | None = None
    # 自动模式：propose_* 生成的变更由系统立即接受，无需用户手动确认。
    # 注意：仍然走 PendingChange 通道（变更记录保留、可撤销），只是把"人点接受"
    # 换成"系统自动接受"。默认关闭（确认模式）。
    auto_mode: bool = False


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
    image_ids_json: str | None  # user 消息附带的图片 id（JSON 数组字符串，前端自行解析）
    created_at: datetime
