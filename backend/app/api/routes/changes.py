"""待确认变更路由：列表 / 接受 / 拒绝 / 批量接受 / 撤销。

前端三个消费方：
- 日历预览块（虚线 ghost，块上 ✓/✗）
- 侧边栏变更卡片（含 Diff 与「全部接受」）
- 已接受卡片的「撤销」按钮
"""
from typing import Literal

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.change import AcceptAllRequest, PendingChangeRead
from app.services import changes as changes_service

router = APIRouter(prefix="/api/changes", tags=["changes"])


@router.get("", response_model=list[PendingChangeRead])
def list_changes(
    status: Literal["pending", "accepted", "rejected", "undone", "all"] = "all",
    db: Session = Depends(get_db),
):
    """列出变更。series 类变更会附带实时展开的 preview_events（整学期预览）。"""
    return changes_service.list_changes(db, status=status)


@router.post("/accept-all", response_model=list[PendingChangeRead])
def accept_all(payload: AcceptAllRequest, db: Session = Depends(get_db)):
    """批量接受（同一事务：全部成功或全部回滚）。ids 为空 = 全部 pending。"""
    return changes_service.accept_all(db, ids=payload.ids)


@router.post("/{change_id}/accept", response_model=PendingChangeRead)
def accept_change(change_id: int, db: Session = Depends(get_db)):
    return changes_service.accept_change(db, change_id)


@router.post("/{change_id}/reject", response_model=PendingChangeRead)
def reject_change(change_id: int, db: Session = Depends(get_db)):
    return changes_service.reject_change(db, change_id)


@router.post("/{change_id}/undo", response_model=PendingChangeRead)
def undo_change(change_id: int, db: Session = Depends(get_db)):
    return changes_service.undo_change(db, change_id)
