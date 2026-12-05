"""日程业务逻辑。

范围查询语义：返回与 [start, end] 窗口「有交集」的日程——
    event.end_at >= start  且  event.start_at <= end
这是日历视图的标准取数方式（一次取一周/一月），跨窗口边界的日程不会漏。

关系加载统一用 selectinload 预取 category：避免序列化响应时触发
懒加载（会话可能已关闭，会抛 LazyLoadError），也避免 N+1 查询。
"""
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import BadRequestError, NotFoundError
from app.models import Category, Event, EventSeries
from app.schemas.event import EventCreate, EventUpdate


def list_events(
    db: Session,
    *,
    start: datetime | None = None,
    end: datetime | None = None,
    category_id: int | None = None,
) -> list[Event]:
    stmt = select(Event).options(selectinload(Event.category))
    if start is not None:
        stmt = stmt.where(Event.end_at >= start)
    if end is not None:
        stmt = stmt.where(Event.start_at <= end)
    if category_id is not None:
        stmt = stmt.where(Event.category_id == category_id)
    stmt = stmt.order_by(Event.start_at, Event.id)
    return list(db.scalars(stmt))


def get_event(db: Session, event_id: int) -> Event:
    event = db.scalar(
        select(Event).options(selectinload(Event.category)).where(Event.id == event_id)
    )
    if event is None:
        raise NotFoundError(f"日程 {event_id} 不存在")
    return event


def create_event(db: Session, payload: EventCreate) -> Event:
    data = payload.model_dump()
    if data.get("category_id") is not None and db.get(Category, data["category_id"]) is None:
        raise NotFoundError(f"分类 {data['category_id']} 不存在")
    if data.get("series_id") is not None and db.get(EventSeries, data["series_id"]) is None:
        raise NotFoundError(f"日程系列 {data['series_id']} 不存在")
    event = Event(**data)  # 阶段 4 起，Agent 写入会经由 PendingChange 落到这里
    db.add(event)
    db.commit()
    return get_event(db, event.id)


def update_event(db: Session, event_id: int, payload: EventUpdate) -> Event:
    event = get_event(db, event_id)
    changes = payload.model_dump(exclude_unset=True)

    # 跨字段校验：用「本次修改值 + 库中现值」合并后判断
    start = changes.get("start_at", event.start_at)
    end = changes.get("end_at", event.end_at)
    if end <= start:
        raise BadRequestError("结束时间必须晚于开始时间")

    if changes.get("category_id") is not None and db.get(Category, changes["category_id"]) is None:
        raise NotFoundError(f"分类 {changes['category_id']} 不存在")

    for field, value in changes.items():
        setattr(event, field, value)
    db.commit()
    return get_event(db, event_id)


def delete_event(db: Session, event_id: int) -> None:
    event = get_event(db, event_id)
    db.delete(event)
    db.commit()
