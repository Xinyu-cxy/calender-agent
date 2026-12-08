"""待确认变更（PendingChange）的 API 契约。"""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class SeriesPreviewEvent(BaseModel):
    """课表变更展开后的单节预览（后端实时算好，前端直接渲染虚线块）。"""

    title: str
    start_at: datetime
    end_at: datetime
    location: str = ""
    category_id: int | None = None


class PendingChangeRead(BaseModel):
    id: int
    entity_type: Literal["event", "todo", "series", "preference", "category"]
    operation: Literal["create", "update", "delete"]
    entity_id: int | None
    payload: dict  # create=完整字段 / update=变更字段 / delete={} / series=整份课表定义
    # update/delete 时目标的当前状态（响应时实时组装，供前端做 Diff 与预览定位）
    entity_snapshot: dict | None = None
    # entity_type='series' 时：展开后的预览实例列表，其余为 null
    preview_events: list[SeriesPreviewEvent] | None = None
    status: Literal["pending", "accepted", "rejected", "undone"]
    conversation_id: int | None
    source_message_id: int | None
    created_at: datetime
    resolved_at: datetime | None


class AcceptAllRequest(BaseModel):
    """批量接受。ids 为空 = 接受当前全部 pending 变更（一个事务）。"""

    ids: list[int] | None = None
