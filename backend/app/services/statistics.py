"""统计分析服务（阶段 8 自然语言复盘）。

「工具算、模型说」原则的又一落点：所有数字（时长聚合、每日空闲、待办计数）
都在本模块确定性计算，模型只负责把结果组织成自然语言回答——
绝不让 LLM 心算统计数字（幻觉重灾区）。

每日空闲分钟数复用 planning.day_windows（遵守睡眠/午休偏好），
与排期算法同一口径，保证「哪天最闲」的答案和实际排期能力一致。
"""
from datetime import datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import local_now
from app.models import Todo
from app.services import events as events_service
from app.services import planning as planning_service
from app.services import preferences as preferences_service

MAX_BY_DAY_SPAN = 62  # 按天统计的最大跨度，防止超大范围拖垮查询


def _minutes(a: datetime, b: datetime) -> int:
    return max(0, int((b - a).total_seconds() // 60))


def compute_statistics(
    db: Session, start: datetime, end: datetime, keyword: str | None = None
) -> dict:
    events = events_service.list_events(db, start=start, end=end)
    if keyword:
        kw = keyword.lower()
        events = [
            e for e in events
            if kw in e.title.lower() or kw in (e.description or "").lower()
        ]

    total_busy = 0
    by_cat: dict[str, dict] = {}
    by_source = {"manual": 0, "agent": 0}
    for e in events:
        mins = _minutes(max(e.start_at, start), min(e.end_at, end))  # 裁剪到统计窗口
        total_busy += mins
        key = e.category.name if e.category else "未分类"
        slot = by_cat.setdefault(key, {"minutes": 0, "count": 0})
        slot["minutes"] += mins
        slot["count"] += 1
        by_source[e.source if e.source in by_source else "manual"] += mins

    by_day: list[dict] = []
    if (end.date() - start.date()).days + 1 <= MAX_BY_DAY_SPAN:
        prefs = preferences_service.get_preferences(db)
        day = start.date()
        while day <= end.date():
            d0 = datetime.combine(day, time.min)
            d1 = datetime.combine(day, time.max)
            day_events = [e for e in events if e.start_at < d1 and e.end_at > d0]
            busy = sum(_minutes(max(e.start_at, d0), min(e.end_at, d1)) for e in day_events)
            free = sum(
                _minutes(gs, ge)
                for gs, ge in planning_service.day_windows(db, prefs, day, d0, d1)
            )
            by_day.append({
                "date": day.isoformat(),
                "busy_minutes": busy,
                "free_minutes": free,
                "event_count": len(day_events),
            })
            day += timedelta(days=1)

    now = local_now()
    todos = list(db.scalars(select(Todo)))
    done = sum(1 for t in todos if t.status == "done")
    overdue = sum(1 for t in todos if t.status == "pending" and t.due_at and t.due_at < now)

    return {
        "range": {
            "start": start.isoformat(timespec="minutes"),
            "end": end.isoformat(timespec="minutes"),
        },
        "keyword": keyword,
        "event_count": len(events),
        "total_busy_minutes": total_busy,
        "by_category": sorted(
            ({"category": k, **v} for k, v in by_cat.items()),
            key=lambda x: -x["minutes"],
        ),
        "by_source_minutes": by_source,
        "by_day": by_day,
        "todos": {
            "total": len(todos), "done": done,
            "pending": len(todos) - done, "overdue": overdue,
        },
    }
