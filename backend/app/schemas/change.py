"""待确认变更（PendingChange）的 API 契约。"""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class PendingChangeRead(BaseModel):
    id: int
    entity_type: Literal["event", "todo"]
    operation: Literal["create", "update", "delete"]
    entity_id: int | None
    payload: dict  # create=完整字段 / update=变更字段 / delete={}
    # update/delete 时目标的当前状态（响应时实时组装，供前端做 Diff 与预览定位）
    entity_snapshot: dict | None = None
    status: Literal["pending", "accepted", "rejected", "undone"]
    conversation_id: int | None
    created_at: datetime
    resolved_at: datetime | None


class AcceptAllRequest(BaseModel):
    """批量接受。ids 为空 = 接受当前全部 pending 变更（一个事务）。"""

    ids: list[int] | None = None
