"""学习偏好服务：读取（自动建默认行）与序列化。

写入不走这里——AI 修改偏好必须经 propose_preferences -> PendingChange -> 用户确认
（services/changes.py 的 _apply_preference_change），与日程写入同一套纪律。
"""
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import UserPreference


def get_preferences(db: Session) -> UserPreference:
    """获取当前用户的偏好行；不存在则按默认值创建（读时惰性初始化）。"""
    prefs = db.scalar(select(UserPreference).where(UserPreference.user_id == 1))
    if prefs is None:
        prefs = UserPreference(user_id=1)
        db.add(prefs)
        db.commit()
        db.refresh(prefs)
    return prefs


def to_dict(p: UserPreference) -> dict:
    """API/工具响应格式（busy_windows 解析为列表）。"""
    return {
        "sleep_start": p.sleep_start,
        "sleep_end": p.sleep_end,
        "daily_max_minutes": p.daily_max_minutes,
        "weekend_max_minutes": p.weekend_max_minutes,
        "block_min_minutes": p.block_min_minutes,
        "block_max_minutes": p.block_max_minutes,
        "busy_windows": json.loads(p.busy_windows_json or "[]"),
        "notes": p.notes,
    }
