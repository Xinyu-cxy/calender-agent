"""学习偏好路由（只读）。

写入不提供 REST 接口：偏好由 Agent 通过 propose_preferences 提议、
经 PendingChange 用户确认后生效（与日程写入同一套纪律，全程可审计可撤销）。
"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.preference import PreferenceRead
from app.services import preferences as preferences_service

router = APIRouter(prefix="/api/preferences", tags=["preferences"])


@router.get("", response_model=PreferenceRead)
def get_preferences(db: Session = Depends(get_db)):
    return preferences_service.to_dict(preferences_service.get_preferences(db))
