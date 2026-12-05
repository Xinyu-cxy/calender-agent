"""日程路由：CRUD + 时间范围/分类查询。"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.common import LocalDatetime
from app.schemas.event import EventCreate, EventRead, EventUpdate
from app.services import events as events_service

router = APIRouter(prefix="/api/events", tags=["events"])


@router.get("", response_model=list[EventRead])
def list_events(
    start: LocalDatetime | None = None,
    end: LocalDatetime | None = None,
    category_id: int | None = None,
    db: Session = Depends(get_db),
):
    """查询日程。范围语义：返回与 [start, end] 有交集的日程（日历视图按周/月取数）。"""
    return events_service.list_events(db, start=start, end=end, category_id=category_id)


@router.post("", response_model=EventRead, status_code=201)
def create_event(payload: EventCreate, db: Session = Depends(get_db)):
    return events_service.create_event(db, payload)


@router.get("/{event_id}", response_model=EventRead)
def get_event(event_id: int, db: Session = Depends(get_db)):
    return events_service.get_event(db, event_id)


@router.patch("/{event_id}", response_model=EventRead)
def update_event(event_id: int, payload: EventUpdate, db: Session = Depends(get_db)):
    return events_service.update_event(db, event_id, payload)


@router.delete("/{event_id}", status_code=204)
def delete_event(event_id: int, db: Session = Depends(get_db)):
    events_service.delete_event(db, event_id)
