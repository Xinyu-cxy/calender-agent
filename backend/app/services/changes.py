"""待确认变更（PendingChange）业务逻辑：提议、查询、接受、拒绝、撤销。

Human-in-the-loop 的服务层实现，两个关键设计：

1. **事务边界**：单条 accept/reject/undo 各自一次 commit；accept_all 把整批
   变更应用完才统一 commit——任何一条失败则整批 rollback，日历不会出现
   "接受了一半"的中间态。
2. **撤销的数据基础**：accept 时记录 before_snapshot（update/delete 的目标
   原值）或 applied_entity_id（create 的新实体 id），undo 据此逆向恢复。

提议（propose_*）入口同时被 Agent 工具层调用——校验规则与手动 API 完全同源
（复用 EventCreate/TodoCreate 契约），AI 没有特权。
"""
import json
from datetime import datetime

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestError, NotFoundError
from app.db.session import local_now
from app.models import Event, PendingChange, Todo
from app.schemas.event import EventCreate
from app.schemas.todo import TodoCreate

# 各实体允许 AI 提议的字段白名单（series_id 等内部字段不开放给工具层）
EVENT_CREATE_FIELDS = ("title", "description", "location", "start_at", "end_at", "category_id")
EVENT_UPDATE_FIELDS = EVENT_CREATE_FIELDS
TODO_CREATE_FIELDS = ("title", "description", "due_at", "estimate_minutes", "status")
TODO_UPDATE_FIELDS = TODO_CREATE_FIELDS

_DATETIME_FIELDS = {"start_at", "end_at", "due_at"}


# ---------- 基础工具 ----------


def _dt_to_iso(v):
    return v.isoformat(timespec="seconds") if isinstance(v, datetime) else v


def _parse_dt(v) -> datetime | None:
    if v is None or isinstance(v, datetime):
        return v
    return datetime.fromisoformat(str(v))


def _normalize(data: dict) -> dict:
    """datetime -> ISO 字符串，保证 payload 可 JSON 序列化。"""
    return {k: _dt_to_iso(v) for k, v in data.items()}


def _event_to_dict(e: Event) -> dict:
    return {
        "id": e.id,
        "title": e.title,
        "description": e.description,
        "location": e.location,
        "start_at": _dt_to_iso(e.start_at),
        "end_at": _dt_to_iso(e.end_at),
        "category_id": e.category_id,
        "category": (
            {"id": e.category.id, "name": e.category.name, "color": e.category.color}
            if e.category
            else None
        ),
        "source": e.source,
    }


def _todo_to_dict(t: Todo) -> dict:
    return {
        "id": t.id,
        "title": t.title,
        "description": t.description,
        "due_at": _dt_to_iso(t.due_at),
        "status": t.status,
        "estimate_minutes": t.estimate_minutes,
        "source": t.source,
    }


def _validate_event_payload(data: dict) -> dict:
    """用 EventCreate 契约校验（与手动创建同一套规则），返回归一化 dict。"""
    return _normalize(EventCreate(**data).model_dump(exclude={"series_id"}))


def _validate_todo_payload(data: dict) -> dict:
    return _normalize(TodoCreate(**data).model_dump())


# ---------- 提议（Agent 工具层调用） ----------


def propose_event_changes(
    db: Session, raw_changes: list[dict], conversation_id: int | None = None
) -> dict:
    """把一批事件变更提议存为 PendingChange（不碰 Event 表）。逐条校验，坏一条不影响其他。"""
    created: list[PendingChange] = []
    errors: list[dict] = []

    for idx, raw in enumerate(raw_changes):
        try:
            op = raw.get("operation")
            if op == "create":
                fields = {k: v for k, v in raw.items() if k in EVENT_CREATE_FIELDS}
                payload = _validate_event_payload(fields)
                change = PendingChange(
                    entity_type="event", operation="create",
                    payload=json.dumps(payload, ensure_ascii=False),
                    conversation_id=conversation_id,
                )
            elif op in ("update", "delete"):
                entity_id = raw.get("event_id")
                if entity_id is None:
                    raise BadRequestError(f"第{idx + 1}条：update/delete 必须提供 event_id")
                event = db.get(Event, int(entity_id))
                if event is None:
                    raise NotFoundError(f"第{idx + 1}条：日程 {entity_id} 不存在")
                if op == "update":
                    patch = {k: v for k, v in raw.items() if k in EVENT_UPDATE_FIELDS}
                    if not patch:
                        raise BadRequestError(f"第{idx + 1}条：update 至少包含一个要修改的字段")
                    # 合并后校验时间（与 events_service.update_event 同口径）
                    start = _parse_dt(patch.get("start_at")) or event.start_at
                    end = _parse_dt(patch.get("end_at")) or event.end_at
                    if end <= start:
                        raise BadRequestError(f"第{idx + 1}条：结束时间必须晚于开始时间")
                    payload = _normalize(patch)
                else:
                    payload = {}
                change = PendingChange(
                    entity_type="event", operation=op, entity_id=event.id,
                    payload=json.dumps(payload, ensure_ascii=False),
                    conversation_id=conversation_id,
                )
            else:
                raise BadRequestError(f"第{idx + 1}条：未知 operation '{op}'")
        except (BadRequestError, NotFoundError) as exc:
            errors.append({"index": idx, "error": exc.detail})
            continue
        except (ValidationError, ValueError, TypeError) as exc:
            errors.append({"index": idx, "error": f"参数校验失败: {exc}"})
            continue
        db.add(change)
        created.append(change)

    db.commit()
    for c in created:
        db.refresh(c)
    return {
        "proposed": len(created),
        "change_ids": [c.id for c in created],
        "errors": errors,
        "note": "变更已存为预览（pending），需用户在界面上确认后才会生效",
    }


def propose_todo_changes(
    db: Session, raw_changes: list[dict], conversation_id: int | None = None
) -> dict:
    """同 propose_event_changes，作用于 Todo。"""
    created: list[PendingChange] = []
    errors: list[dict] = []

    for idx, raw in enumerate(raw_changes):
        try:
            op = raw.get("operation")
            if op == "create":
                fields = {k: v for k, v in raw.items() if k in TODO_CREATE_FIELDS}
                payload = _validate_todo_payload(fields)
                change = PendingChange(
                    entity_type="todo", operation="create",
                    payload=json.dumps(payload, ensure_ascii=False),
                    conversation_id=conversation_id,
                )
            elif op in ("update", "delete"):
                entity_id = raw.get("todo_id")
                if entity_id is None:
                    raise BadRequestError(f"第{idx + 1}条：update/delete 必须提供 todo_id")
                todo = db.get(Todo, int(entity_id))
                if todo is None:
                    raise NotFoundError(f"第{idx + 1}条：待办 {entity_id} 不存在")
                if op == "update":
                    patch = {k: v for k, v in raw.items() if k in TODO_UPDATE_FIELDS}
                    if not patch:
                        raise BadRequestError(f"第{idx + 1}条：update 至少包含一个要修改的字段")
                    payload = _normalize(patch)
                else:
                    payload = {}
                change = PendingChange(
                    entity_type="todo", operation=op, entity_id=todo.id,
                    payload=json.dumps(payload, ensure_ascii=False),
                    conversation_id=conversation_id,
                )
            else:
                raise BadRequestError(f"第{idx + 1}条：未知 operation '{op}'")
        except (BadRequestError, NotFoundError) as exc:
            errors.append({"index": idx, "error": exc.detail})
            continue
        except (ValidationError, ValueError, TypeError) as exc:
            errors.append({"index": idx, "error": f"参数校验失败: {exc}"})
            continue
        db.add(change)
        created.append(change)

    db.commit()
    for c in created:
        db.refresh(c)
    return {
        "proposed": len(created),
        "change_ids": [c.id for c in created],
        "errors": errors,
        "note": "变更已存为预览（pending），需用户在界面上确认后才会生效",
    }


# ---------- 查询 ----------


def get_change(db: Session, change_id: int) -> PendingChange:
    change = db.get(PendingChange, change_id)
    if change is None:
        raise NotFoundError(f"变更 {change_id} 不存在")
    return change


def _change_to_read(db: Session, change: PendingChange) -> dict:
    """组装 API 响应：payload 解析 + update/delete 附目标实时的当前状态。"""
    snapshot = None
    if change.operation in ("update", "delete") and change.entity_id is not None:
        if change.entity_type == "event":
            entity = db.get(Event, change.entity_id)
            snapshot = _event_to_dict(entity) if entity else None
        else:
            entity = db.get(Todo, change.entity_id)
            snapshot = _todo_to_dict(entity) if entity else None
    return {
        "id": change.id,
        "entity_type": change.entity_type,
        "operation": change.operation,
        "entity_id": change.entity_id,
        "payload": json.loads(change.payload),
        "entity_snapshot": snapshot,
        "status": change.status,
        "conversation_id": change.conversation_id,
        "created_at": change.created_at,
        "resolved_at": change.resolved_at,
    }


def list_changes(db: Session, status: str = "all") -> list[dict]:
    stmt = select(PendingChange).order_by(PendingChange.id.desc())
    if status != "all":
        stmt = stmt.where(PendingChange.status == status)
    return [_change_to_read(db, c) for c in db.scalars(stmt)]


# ---------- 接受 / 拒绝 / 撤销 ----------


def _apply_event_change(db: Session, change: PendingChange, payload: dict) -> None:
    """应用单条事件变更。不 commit——事务边界由调用方（accept/accept_all）统一控制。"""
    if change.operation == "create":
        data = _validate_event_payload(payload)  # 应用前重新校验（防提议后规则/数据漂移）
        event = Event(
            title=data["title"],
            description=data.get("description") or "",
            location=data.get("location") or "",
            start_at=_parse_dt(data["start_at"]),
            end_at=_parse_dt(data["end_at"]),
            category_id=data.get("category_id"),
            source="agent",  # 来源标记：AI 提议并经用户确认
        )
        db.add(event)
        db.flush()  # 拿到自增 id，供 undo 使用
        change.applied_entity_id = event.id
    elif change.operation == "update":
        event = db.get(Event, change.entity_id)
        if event is None:
            raise BadRequestError(f"目标日程 {change.entity_id} 已不存在，无法应用变更 {change.id}")
        change.before_snapshot = json.dumps(
            {k: _dt_to_iso(getattr(event, k)) for k in payload}, ensure_ascii=False
        )
        for field, value in payload.items():
            setattr(event, field, _parse_dt(value) if field in _DATETIME_FIELDS else value)
    elif change.operation == "delete":
        event = db.get(Event, change.entity_id)
        if event is None:
            raise BadRequestError(f"目标日程 {change.entity_id} 已不存在，无法应用变更 {change.id}")
        snap = _event_to_dict(event)
        snap.pop("id")  # undo 重建时分配新 id
        change.before_snapshot = json.dumps(snap, ensure_ascii=False)
        db.delete(event)


def _apply_todo_change(db: Session, change: PendingChange, payload: dict) -> None:
    if change.operation == "create":
        data = _validate_todo_payload(payload)
        todo = Todo(
            title=data["title"],
            description=data.get("description") or "",
            due_at=_parse_dt(data.get("due_at")),
            estimate_minutes=data.get("estimate_minutes"),
            status=data.get("status") or "pending",
            source="agent",
        )
        db.add(todo)
        db.flush()
        change.applied_entity_id = todo.id
    elif change.operation == "update":
        todo = db.get(Todo, change.entity_id)
        if todo is None:
            raise BadRequestError(f"目标待办 {change.entity_id} 已不存在，无法应用变更 {change.id}")
        change.before_snapshot = json.dumps(
            {k: _dt_to_iso(getattr(todo, k)) for k in payload}, ensure_ascii=False
        )
        for field, value in payload.items():
            setattr(todo, field, _parse_dt(value) if field in _DATETIME_FIELDS else value)
    elif change.operation == "delete":
        todo = db.get(Todo, change.entity_id)
        if todo is None:
            raise BadRequestError(f"目标待办 {change.entity_id} 已不存在，无法应用变更 {change.id}")
        snap = _todo_to_dict(todo)
        snap.pop("id")
        change.before_snapshot = json.dumps(snap, ensure_ascii=False)
        db.delete(todo)


def _apply_change(db: Session, change: PendingChange) -> None:
    if change.status != "pending":
        raise BadRequestError(f"变更 {change.id} 当前状态为 {change.status}，无法接受")
    payload = json.loads(change.payload)
    if change.entity_type == "event":
        _apply_event_change(db, change, payload)
    elif change.entity_type == "todo":
        _apply_todo_change(db, change, payload)
    else:
        raise BadRequestError(f"变更 {change.id} 的实体类型未知: {change.entity_type}")
    change.status = "accepted"
    change.resolved_at = local_now()


def accept_change(db: Session, change_id: int) -> dict:
    change = get_change(db, change_id)
    _apply_change(db, change)
    db.commit()
    return _change_to_read(db, change)


def accept_all(db: Session, ids: list[int] | None = None) -> list[dict]:
    """批量接受：全部应用成功才一次 commit（同一事务）；任何一条失败整批回滚。"""
    stmt = select(PendingChange).where(PendingChange.status == "pending").order_by(PendingChange.id)
    if ids:
        stmt = stmt.where(PendingChange.id.in_(ids))
    changes = list(db.scalars(stmt))
    if not changes:
        return []
    try:
        for change in changes:
            _apply_change(db, change)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return [_change_to_read(db, c) for c in changes]


def reject_change(db: Session, change_id: int) -> dict:
    change = get_change(db, change_id)
    if change.status != "pending":
        raise BadRequestError(f"变更 {change.id} 当前状态为 {change.status}，无法拒绝")
    change.status = "rejected"
    change.resolved_at = local_now()
    db.commit()
    return _change_to_read(db, change)


def _undo_event_change(db: Session, change: PendingChange) -> None:
    if change.operation == "create":
        event = db.get(Event, change.applied_entity_id) if change.applied_entity_id else None
        if event is None:
            raise BadRequestError(f"变更 {change.id} 创建的日程已不存在，无法撤销")
        db.delete(event)
    elif change.operation == "update":
        event = db.get(Event, change.entity_id)
        if event is None:
            raise BadRequestError(f"目标日程 {change.entity_id} 已不存在，无法撤销变更 {change.id}")
        before = json.loads(change.before_snapshot or "{}")
        for field, value in before.items():
            setattr(event, field, _parse_dt(value) if field in _DATETIME_FIELDS else value)
    elif change.operation == "delete":
        snap = json.loads(change.before_snapshot or "{}")
        db.add(
            Event(
                title=snap.get("title", ""),
                description=snap.get("description", ""),
                location=snap.get("location", ""),
                start_at=_parse_dt(snap["start_at"]),
                end_at=_parse_dt(snap["end_at"]),
                category_id=snap.get("category_id"),
                source=snap.get("source", "agent"),
            )
        )


def _undo_todo_change(db: Session, change: PendingChange) -> None:
    if change.operation == "create":
        todo = db.get(Todo, change.applied_entity_id) if change.applied_entity_id else None
        if todo is None:
            raise BadRequestError(f"变更 {change.id} 创建的待办已不存在，无法撤销")
        db.delete(todo)
    elif change.operation == "update":
        todo = db.get(Todo, change.entity_id)
        if todo is None:
            raise BadRequestError(f"目标待办 {change.entity_id} 已不存在，无法撤销变更 {change.id}")
        before = json.loads(change.before_snapshot or "{}")
        for field, value in before.items():
            setattr(todo, field, _parse_dt(value) if field in _DATETIME_FIELDS else value)
    elif change.operation == "delete":
        snap = json.loads(change.before_snapshot or "{}")
        db.add(
            Todo(
                title=snap.get("title", ""),
                description=snap.get("description", ""),
                due_at=_parse_dt(snap.get("due_at")),
                estimate_minutes=snap.get("estimate_minutes"),
                status=snap.get("status", "pending"),
                source=snap.get("source", "agent"),
            )
        )


def undo_change(db: Session, change_id: int) -> dict:
    """撤销一条已接受的变更（accepted -> undone），逆向恢复数据。"""
    change = get_change(db, change_id)
    if change.status != "accepted":
        raise BadRequestError(f"变更 {change.id} 状态为 {change.status}，仅已接受的可撤销")
    if change.entity_type == "event":
        _undo_event_change(db, change)
    else:
        _undo_todo_change(db, change)
    change.status = "undone"
    change.resolved_at = local_now()
    db.commit()
    return _change_to_read(db, change)
