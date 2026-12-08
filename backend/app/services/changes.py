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
import re
from datetime import datetime, time, timedelta

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestError, ConflictError, NotFoundError
from app.db.session import local_now
from app.models import Category, Event, EventSeries, PendingChange, Todo
from app.schemas.event import EventCreate, EventUpdate
from app.schemas.preference import PreferencePatch
from app.schemas.series import SeriesProposePayload
from app.schemas.todo import TodoCreate, TodoUpdate
from app.services import conflicts as conflicts_service
from app.services import planning as planning_service
from app.services import preferences as preferences_service
from app.services import series as series_service

# 各实体允许 AI 提议的字段白名单（series_id 等内部字段不开放给工具层；
# plan_task 仅由 propose_study_plan/propose_reschedule 内部写入）
EVENT_CREATE_FIELDS = (
    "title", "description", "location", "start_at", "end_at", "category_id", "plan_task",
)
EVENT_UPDATE_FIELDS = EVENT_CREATE_FIELDS
TODO_CREATE_FIELDS = ("title", "description", "due_at", "estimate_minutes", "status")
TODO_UPDATE_FIELDS = TODO_CREATE_FIELDS

_DATETIME_FIELDS = {"start_at", "end_at", "due_at"}

# 一次课表批量展开的实例数上限（防误填日期展开出天文数字）
MAX_SERIES_EVENTS = 500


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


def _clean_fk_id(value):
    """LLM 常把「无/空」输出成 0 或空串（如 category_id=0）：归一化为 None。

    0 不是合法自增 id，直接落库会触发外键约束（真实事故：Qwen 提议
    category_id=0，accept 时 IntegrityError）。对外宽容、对内严格：
    工具层归一化，schema 层 ge=1 拒绝（手动 API 传 0 会 422）。
    """
    if value is None or value == "" or value == 0 or value == "0":
        return None
    return value


def _ensure_category_exists(db: Session, category_id) -> None:
    """提议时检查分类存在（与手动 API events_service 同源规则，AI 无特权）。"""
    if category_id is not None and db.get(Category, category_id) is None:
        raise NotFoundError(f"分类 {category_id} 不存在")


def _check_category_for_apply(db: Session, change: PendingChange, category_id) -> None:
    """accept 时的外键漂移检查：分类可能在提议之后被用户删除。"""
    if category_id is not None and db.get(Category, category_id) is None:
        raise BadRequestError(f"变更 {change.id} 引用的分类 {category_id} 已不存在，无法应用")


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
        "plan_task": e.plan_task,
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
    db: Session,
    raw_changes: list[dict],
    conversation_id: int | None = None,
    source_message_id: int | None = None,
) -> dict:
    """把一批事件变更提议存为 PendingChange（不碰 Event 表）。逐条校验，坏一条不影响其他。"""
    created: list[PendingChange] = []
    errors: list[dict] = []

    for idx, raw in enumerate(raw_changes):
        try:
            op = raw.get("operation")
            if op == "create":
                fields = {k: v for k, v in raw.items() if k in EVENT_CREATE_FIELDS}
                if "category_id" in fields:
                    fields["category_id"] = _clean_fk_id(fields["category_id"])
                _ensure_category_exists(db, fields.get("category_id"))
                payload = _validate_event_payload(fields)
                change = PendingChange(
                    entity_type="event", operation="create",
                    payload=json.dumps(payload, ensure_ascii=False),
                    conversation_id=conversation_id,
                    source_message_id=source_message_id,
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
                    if "category_id" in patch:
                        patch["category_id"] = _clean_fk_id(patch["category_id"])
                    _ensure_category_exists(db, patch.get("category_id"))
                    # 与手动 PATCH 同源校验（类型/长度），再合并校验时间
                    validated = EventUpdate(**patch).model_dump(exclude_unset=True)
                    start = validated.get("start_at") or event.start_at
                    end = validated.get("end_at") or event.end_at
                    if end <= start:
                        raise BadRequestError(f"第{idx + 1}条：结束时间必须晚于开始时间")
                    payload = _normalize(dict(validated))
                else:
                    payload = {}
                change = PendingChange(
                    entity_type="event", operation=op, entity_id=event.id,
                    payload=json.dumps(payload, ensure_ascii=False),
                    conversation_id=conversation_id,
                    source_message_id=source_message_id,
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
    result = {
        "proposed": len(created),
        "change_ids": [c.id for c in created],
        "errors": errors,
        "note": "变更已存为预览（pending），需用户在界面上确认后才会生效",
    }
    conflicts = _collect_conflicts(db, created)
    if conflicts:
        result["conflicts"] = conflicts
        result["conflict_hint"] = (
            "以上变更与现有日程时间重叠（系统允许重叠，预览照常生成）。"
            "必须如实告知用户冲突详情；若用户没有明确表示要重叠，"
            "用 ask_user 提供「改用建议时段 / 保持重叠 / 另定时间」的选择。"
        )
    return result


def _collect_conflicts(db: Session, created: list[PendingChange]) -> list[dict]:
    """提议兜底：即使模型跳过了 check_time_conflicts，结果里也带上冲突信息。"""
    notes: list[dict] = []
    for c in created:
        if c.entity_type != "event" or c.operation == "delete":
            continue
        payload = json.loads(c.payload)
        exclude = None
        if c.operation == "create":
            start, end = _parse_dt(payload.get("start_at")), _parse_dt(payload.get("end_at"))
        else:
            entity = db.get(Event, c.entity_id) if c.entity_id else None
            if entity is None:
                continue
            start = _parse_dt(payload.get("start_at")) or entity.start_at
            end = _parse_dt(payload.get("end_at")) or entity.end_at
            exclude = c.entity_id
        if start is None or end is None:
            continue
        overlaps = conflicts_service.find_conflicts(db, start, end, exclude_event_id=exclude)
        if overlaps:
            notes.append({
                "change_id": c.id,
                "conflicts": [
                    {
                        "id": e.id,
                        "title": e.title,
                        "start": e.start_at.strftime("%Y-%m-%d %H:%M"),
                        "end": e.end_at.strftime("%H:%M"),
                    }
                    for e in overlaps
                ],
            })
    return notes


def propose_todo_changes(
    db: Session,
    raw_changes: list[dict],
    conversation_id: int | None = None,
    source_message_id: int | None = None,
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
                    source_message_id=source_message_id,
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
                    # 与手动 PATCH 同源校验（status Literal、字段长度等）
                    validated = TodoUpdate(**patch).model_dump(exclude_unset=True)
                    payload = _normalize(dict(validated))
                else:
                    payload = {}
                change = PendingChange(
                    entity_type="todo", operation=op, entity_id=todo.id,
                    payload=json.dumps(payload, ensure_ascii=False),
                    conversation_id=conversation_id,
                    source_message_id=source_message_id,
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


def propose_series(
    db: Session,
    payload_dict: dict,
    conversation_id: int | None = None,
    source_message_id: int | None = None,
) -> dict:
    """提议整批重复日程（课表）：一条 PendingChange（entity_type='series'），
    接受时一次性展开为 EventSeries + 全部 Event 实例（同一事务），
    撤销时按 series_id 整组删除。

    展开由 services/series.expand_patterns 确定性计算，
    提议时先试算一遍以校验模式有效性并把实例数告知模型。
    """
    normalized_payload = dict(payload_dict)
    normalized_payload["category_id"] = _clean_fk_id(normalized_payload.get("category_id"))
    try:
        data = SeriesProposePayload(**normalized_payload)
    except ValidationError as exc:
        return {
            "proposed": 0,
            "change_ids": [],
            "errors": [{"index": 0, "error": f"参数校验失败: {exc.errors()[0]['msg']}"}],
            "note": "课表提议未生成",
        }
    try:
        _ensure_category_exists(db, data.category_id)
    except NotFoundError as exc:
        return {
            "proposed": 0,
            "change_ids": [],
            "errors": [{"index": 0, "error": exc.detail}],
            "note": "课表提议未生成",
        }
    instances = series_service.expand_patterns(
        data.term_start,
        data.term_end,
        [p.model_dump() for p in data.patterns],
        exclude_dates=set(data.exclude_dates),
        category_id=data.category_id,
    )
    if not instances:
        return {
            "proposed": 0,
            "change_ids": [],
            "errors": [{
                "index": 0,
                "error": "展开结果为 0 节课：请检查学期起止日期与每周模式（weekday/时间/单双周）",
            }],
            "note": "课表提议未生成",
        }
    if len(instances) > MAX_SERIES_EVENTS:
        return {
            "proposed": 0,
            "change_ids": [],
            "errors": [{
                "index": 0,
                "error": f"将生成 {len(instances)} 条日程，超过上限 {MAX_SERIES_EVENTS}",
            }],
            "note": "课表提议未生成",
        }
    payload = data.model_dump(mode="json")  # date -> 'YYYY-MM-DD' 字符串
    payload["instance_count"] = len(instances)
    change = PendingChange(
        entity_type="series",
        operation="create",
        payload=json.dumps(payload, ensure_ascii=False),
        conversation_id=conversation_id,
        source_message_id=source_message_id,
    )
    db.add(change)
    db.commit()
    db.refresh(change)
    category = db.get(Category, data.category_id) if data.category_id is not None else None
    return {
        "proposed": 1,
        "change_ids": [change.id],
        "errors": [],
        "instance_count": len(instances),
        "category_id": data.category_id,
        "category_name": category.name if category else None,
        "note": f"整份课表已存为一条待确认预览（共 {len(instances)} 节课），用户确认后整组写入",
    }


def propose_preferences(
    db: Session,
    patch: dict,
    conversation_id: int | None = None,
    source_message_id: int | None = None,
) -> dict:
    """提议更新学习偏好（一条 PendingChange，entity_type='preference'）。"""
    try:
        validated = PreferencePatch(**patch).model_dump(exclude_unset=True)
    except ValidationError as exc:
        return {
            "proposed": 0,
            "change_ids": [],
            "errors": [{"index": 0, "error": f"参数校验失败: {exc.errors()[0]['msg']}"}],
            "note": "偏好提议未生成",
        }
    if not validated:
        return {
            "proposed": 0,
            "change_ids": [],
            "errors": [{"index": 0, "error": "没有有效的偏好字段"}],
            "note": "偏好提议未生成",
        }
    change = PendingChange(
        entity_type="preference",
        operation="update",
        payload=json.dumps(validated, ensure_ascii=False),
        conversation_id=conversation_id,
        source_message_id=source_message_id,
    )
    db.add(change)
    db.commit()
    db.refresh(change)
    return {
        "proposed": 1,
        "change_ids": [change.id],
        "errors": [],
        "note": "偏好更新已存为待确认变更，用户确认后生效",
    }


def propose_category_changes(
    db: Session,
    raw_changes: list[dict],
    conversation_id: int | None = None,
    source_message_id: int | None = None,
) -> dict:
    """提议分类变更（阶段 8 后用户授权 Agent 建分类）：create / update，同样走确认通道。"""
    created: list[PendingChange] = []
    errors: list[dict] = []
    for idx, raw in enumerate(raw_changes):
        try:
            op = raw.get("operation")
            name = str(raw.get("name") or "").strip()
            color = str(raw.get("color") or "#5b5bd6").strip()
            if not name:
                raise BadRequestError(f"第{idx + 1}条：分类名不能为空")
            if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
                raise BadRequestError(f"第{idx + 1}条：颜色必须是 #RRGGBB 格式")
            if op == "create":
                if db.scalar(select(Category.id).where(Category.name == name)):
                    raise ConflictError(f"第{idx + 1}条：分类「{name}」已存在")
                payload, entity_id = {"name": name, "color": color}, None
            elif op == "update":
                cid = raw.get("category_id")
                if cid is None:
                    raise BadRequestError(f"第{idx + 1}条：update 必须提供 category_id")
                cat = db.get(Category, int(cid))
                if cat is None:
                    raise NotFoundError(f"第{idx + 1}条：分类 {cid} 不存在")
                if name != cat.name and db.scalar(
                    select(Category.id).where(Category.name == name, Category.id != cat.id)
                ):
                    raise ConflictError(f"第{idx + 1}条：分类「{name}」已存在")
                payload, entity_id = {"name": name, "color": color}, cat.id
            else:
                raise BadRequestError(f"第{idx + 1}条：未知 operation '{op}'")
        except (BadRequestError, NotFoundError, ConflictError) as exc:
            errors.append({"index": idx, "error": exc.detail})
            continue
        change = PendingChange(
            entity_type="category",
            operation=op,
            entity_id=entity_id,
            payload=json.dumps(payload, ensure_ascii=False),
            conversation_id=conversation_id,
            source_message_id=source_message_id,
        )
        db.add(change)
        created.append(change)
    db.commit()
    for c in created:
        db.refresh(c)
    return {
        "proposed": len(created),
        "change_ids": [c.id for c in created],
        "errors": errors,
        "note": "分类变更已存为待确认预览，用户确认后生效",
    }


def propose_study_plan(
    db: Session,
    args: dict,
    conversation_id: int | None = None,
    source_message_id: int | None = None,
) -> dict:
    """DDL 学习规划：确定性排期后，把每个学习块批量存为 event 类 PendingChange。

    模型只提供 task_title / total_minutes / deadline 三个判断结果，
    具体排哪、切几块全部由 planning.compute_study_plan 计算（算法算、模型说）。
    容量不足时不生成任何提议（feasible=false），由模型如实转告并给建议。
    """
    task_title = str(args.get("task_title") or "").strip()
    if not task_title:
        return {"proposed": 0, "change_ids": [], "feasible": False,
                "errors": [{"index": 0, "error": "task_title 不能为空"}]}
    total_minutes = args.get("total_minutes")
    if not isinstance(total_minutes, int) or total_minutes < 15:
        return {"proposed": 0, "change_ids": [], "feasible": False,
                "errors": [{"index": 0, "error": "total_minutes 必须是 ≥15 的整数"}]}
    try:
        deadline = datetime.fromisoformat(str(args.get("deadline")))
    except (TypeError, ValueError):
        return {"proposed": 0, "change_ids": [], "feasible": False,
                "errors": [{"index": 0, "error": "deadline 格式应为 YYYY-MM-DDTHH:MM:SS"}]}

    plan = planning_service.compute_study_plan(db, total_minutes=total_minutes, deadline=deadline)
    if not plan["feasible"]:
        return {
            "proposed": 0, "change_ids": [], "feasible": False,
            "planned_minutes": plan.get("planned_minutes", 0),
            "capacity_minutes": plan.get("capacity_minutes", 0),
            "total_minutes": total_minutes,
            "errors": [{"index": 0, "error": plan.get("error") or "截止时间前空闲时间不足"}],
            "note": (
                "未生成任何提议。请如实告知用户差距（容量 vs 需求），"
                "并建议：延长截止时间 / 减少任务量 / 调整学习偏好。"
            ),
        }

    blocks = plan["blocks"]
    n = len(blocks)
    created: list[PendingChange] = []
    for i, b in enumerate(blocks):
        payload = _validate_event_payload({
            "title": f"{task_title} {i + 1}/{n}",
            "description": (
                f"AI 学习计划 {i + 1}/{n} 总计 {total_minutes} 分钟"
                f" 截止 {deadline:%m-%d %H:%M}"
            ),
            "location": "",
            "start_at": b["start_at"],
            "end_at": b["end_at"],
            "plan_task": task_title,  # 规划批次标记：动态重排只认带此标记的日程
        })
        change = PendingChange(
            entity_type="event", operation="create",
            payload=json.dumps(payload, ensure_ascii=False),
            conversation_id=conversation_id,
            source_message_id=source_message_id,
        )
        db.add(change)
        created.append(change)
    db.commit()
    for c in created:
        db.refresh(c)
    return {
        "proposed": len(created),
        "change_ids": [c.id for c in created],
        "errors": [],
        "feasible": True,
        "total_minutes": total_minutes,
        "plan_blocks": blocks,
        "note": f"已生成 {len(created)} 个学习块预览，提醒用户确认（可全部接受）",
    }


# 动态重排（阶段 8）：从学习块标题剥离「 i/n」编号得到任务名
# （用户第七轮反馈对比后定版：编号保留斜杠「 i/n」，其余符号如 * · 括号尽量少用）
_BLOCK_SUFFIX_RE = re.compile(r"\s*\d+/\d+$")
# 从学习块描述解析原始截止时间："... · 截止 12-14 23:00"
_DEADLINE_RE = re.compile(r"截止 (\d{2})-(\d{2}) (\d{2}):(\d{2})")


def _resolve_reschedule_deadline(
    raw, events: list[Event], target_date
) -> datetime:
    """重排截止时间的解析优先级：显式参数 > 学习块描述里的原 DDL > 目标日 +7 天。"""
    if raw:
        try:
            return datetime.fromisoformat(str(raw))
        except ValueError:
            pass
    for e in events:
        m = _DEADLINE_RE.search(e.description or "")
        if m:
            month, day, hh, mm = (int(x) for x in m.groups())
            try:
                deadline = datetime(target_date.year, month, day, hh, mm)
            except ValueError:
                continue
            if deadline < datetime.combine(target_date, time.min):
                deadline = datetime(target_date.year + 1, month, day, hh, mm)  # 跨年
            return deadline
    return datetime.combine(target_date + timedelta(days=7), time(23, 59))


def propose_reschedule(
    db: Session,
    args: dict,
    conversation_id: int | None = None,
    source_message_id: int | None = None,
) -> dict:
    """动态重排（"今天没完成，一键顺延"）。

    只重排带 plan_task 标记的 AI 学习块（课表导入、手动日程、普通 AI 提议一律不动）。
    生成一批 PendingChange：删除旧块 + 创建新块（重新走确定性排期，
    仍遵守睡眠/午休/每日上限偏好），用户「全部接受」原子生效。
    按 plan_task 分组分别规划——每个任务保住自己的 DDL。
    """
    raw_date = args.get("date")
    try:
        target_date = (
            datetime.fromisoformat(str(raw_date)).date() if raw_date else local_now().date()
        )
    except ValueError:
        return {"proposed": 0, "change_ids": [], "feasible": False,
                "errors": [{"index": 0, "error": "date 格式应为 YYYY-MM-DD"}]}

    title_filter = str(args.get("title_filter") or "").strip() or None
    day_start = datetime.combine(target_date, time.min)
    day_end = day_start + timedelta(days=1)
    stmt = (
        select(Event)
        .where(Event.start_at >= day_start, Event.start_at < day_end, Event.plan_task.isnot(None))
        .order_by(Event.start_at)
    )
    targets = list(db.scalars(stmt))
    if title_filter:
        targets = [e for e in targets if title_filter in (e.plan_task or "")]
    if not targets:
        return {
            "proposed": 0, "change_ids": [], "feasible": False,
            "errors": [{"index": 0, "error": (
                f"{target_date} 没有可重排的 AI 学习计划块"
                "（仅 plan_task 标记的学习块可顺延，课表/手动日程不受影响）"
            )}],
        }

    # 按任务分组，各自解析 DDL、各自规划（已知限制：多任务组之间的新块互不感知，
    # 极端情况下可能互相重叠；单任务是主流场景，多任务重叠由确认预览兜底）
    groups: dict[str, list[Event]] = {}
    for e in targets:
        groups.setdefault(e.plan_task or e.title, []).append(e)

    created: list[PendingChange] = []
    group_reports = []
    any_infeasible = False
    for task, evs in groups.items():
        total_minutes = sum(int((e.end_at - e.start_at).total_seconds() // 60) for e in evs)
        deadline = _resolve_reschedule_deadline(args.get("deadline"), evs, target_date)
        plan = planning_service.compute_study_plan(
            db, total_minutes=total_minutes, deadline=deadline
        )
        if not plan["feasible"]:
            any_infeasible = True
            group_reports.append({
                "task": task, "minutes": total_minutes, "feasible": False,
                "capacity_minutes": plan.get("capacity_minutes", 0),
                "deadline": deadline.isoformat(timespec="seconds"),
            })
            continue
        blocks = plan["blocks"]
        n = len(blocks)
        for e in evs:
            created.append(PendingChange(
                entity_type="event", operation="delete", entity_id=e.id,
                payload="{}", conversation_id=conversation_id,
                source_message_id=source_message_id,
            ))
        for i, b in enumerate(blocks):
            payload = _validate_event_payload({
                "title": f"{_BLOCK_SUFFIX_RE.sub('', task)} {i + 1}/{n}",
                "description": (
                    f"AI 重排 {i + 1}/{n} 总计 {total_minutes} 分钟"
                    f" 截止 {deadline:%m-%d %H:%M}"
                ),
                "location": "",
                "start_at": b["start_at"],
                "end_at": b["end_at"],
                "plan_task": task,
            })
            created.append(PendingChange(
                entity_type="event", operation="create",
                payload=json.dumps(payload, ensure_ascii=False),
                conversation_id=conversation_id,
                source_message_id=source_message_id,
            ))
        group_reports.append({
            "task": task, "minutes": total_minutes, "feasible": True,
            "old_blocks": len(evs), "new_blocks": n,
            "deadline": deadline.isoformat(timespec="seconds"),
        })

    if not created:
        return {
            "proposed": 0, "change_ids": [], "feasible": False, "groups": group_reports,
            "errors": [{"index": 0, "error": "所有任务在原 DDL 前都排不下"}],
            "note": "未生成任何变更。请如实告知用户容量缺口，建议延长 DDL / 减量 / 调整偏好。",
        }

    db.add_all(created)
    db.commit()
    for c in created:
        db.refresh(c)
    return {
        "proposed": len(created),
        "change_ids": [c.id for c in created],
        "errors": [],
        "feasible": not any_infeasible,
        "groups": group_reports,
        "note": (
            "旧块删除 + 新块创建已全部存为预览，提醒用户「全部接受」原子生效"
            "（部分接受会破坏计划完整性）"
        ),
    }


# ---------- 查询 ----------


def get_change(db: Session, change_id: int) -> PendingChange:
    change = db.get(PendingChange, change_id)
    if change is None:
        raise NotFoundError(f"变更 {change_id} 不存在")
    return change


def _series_preview(payload: dict) -> list[dict]:
    """课表类变更的预览实例（实时展开，前端日历直接渲染虚线块，不必自己算日期）。"""
    try:
        data = SeriesProposePayload(**payload)
    except ValidationError:
        return []
    instances = series_service.expand_patterns(
        data.term_start,
        data.term_end,
        [p.model_dump() for p in data.patterns],
        exclude_dates=set(data.exclude_dates),
        category_id=data.category_id,
    )
    return [
        {
            "title": inst["title"],
            "start_at": inst["start_at"].isoformat(timespec="seconds"),
            "end_at": inst["end_at"].isoformat(timespec="seconds"),
            "location": inst["location"],
            "category_id": inst["category_id"],
        }
        for inst in instances
    ]


def _change_to_read(db: Session, change: PendingChange) -> dict:
    """组装 API 响应：payload 解析 + update/delete 附目标实时的当前状态
    + series 附展开后的预览实例。"""
    payload = json.loads(change.payload)
    snapshot = None
    if change.entity_type == "preference":
        # 偏好变更的 before 侧 = 当前偏好全量（payload 是 after 侧补丁）
        snapshot = preferences_service.to_dict(preferences_service.get_preferences(db))
    elif (
        change.entity_type == "category"
        and change.operation == "update"
        and change.entity_id is not None
    ):
        cat = db.get(Category, change.entity_id)
        snapshot = {"id": cat.id, "name": cat.name, "color": cat.color} if cat else None
    elif change.operation in ("update", "delete") and change.entity_id is not None:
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
        "payload": payload,
        "entity_snapshot": snapshot,
        "preview_events": _series_preview(payload) if change.entity_type == "series" else None,
        "status": change.status,
        "conversation_id": change.conversation_id,
        "source_message_id": change.source_message_id,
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
        _check_category_for_apply(db, change, data.get("category_id"))
        event = Event(
            title=data["title"],
            description=data.get("description") or "",
            location=data.get("location") or "",
            start_at=_parse_dt(data["start_at"]),
            end_at=_parse_dt(data["end_at"]),
            category_id=data.get("category_id"),
            plan_task=data.get("plan_task"),
            source="agent",  # 来源标记：AI 提议并经用户确认
        )
        db.add(event)
        db.flush()  # 拿到自增 id，供 undo 使用
        change.applied_entity_id = event.id
    elif change.operation == "update":
        event = db.get(Event, change.entity_id)
        if event is None:
            raise BadRequestError(f"目标日程 {change.entity_id} 已不存在，无法应用变更 {change.id}")
        _check_category_for_apply(db, change, payload.get("category_id"))
        # 漂移重校验：目标日程可能在提议后被手动改过，合并后再验一次时间
        start = _parse_dt(payload.get("start_at")) or event.start_at
        end = _parse_dt(payload.get("end_at")) or event.end_at
        if end <= start:
            raise BadRequestError(
                f"变更 {change.id} 应用后结束将早于开始（日程可能已被手动修改），请重新提议"
            )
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
    elif change.entity_type == "series":
        _apply_series_change(db, change, payload)
    elif change.entity_type == "preference":
        _apply_preference_change(db, change, payload)
    elif change.entity_type == "category":
        _apply_category_change(db, change, payload)
    else:
        raise BadRequestError(f"变更 {change.id} 的实体类型未知: {change.entity_type}")
    change.status = "accepted"
    change.resolved_at = local_now()


def _apply_category_change(db: Session, change: PendingChange, payload: dict) -> None:
    name = payload.get("name", "")
    color = payload.get("color", "#5b5bd6")
    if change.operation == "create":
        if db.scalar(select(Category.id).where(Category.name == name)):
            raise BadRequestError(f"分类「{name}」已存在，无法应用变更 {change.id}")
        cat = Category(name=name, color=color)
        db.add(cat)
        db.flush()
        change.applied_entity_id = cat.id
    elif change.operation == "update":
        cat = db.get(Category, change.entity_id)
        if cat is None:
            raise BadRequestError(f"目标分类 {change.entity_id} 已不存在，无法应用变更 {change.id}")
        change.before_snapshot = json.dumps(
            {"name": cat.name, "color": cat.color}, ensure_ascii=False
        )
        cat.name = name
        cat.color = color


def _apply_preference_change(db: Session, change: PendingChange, payload: dict) -> None:
    """应用偏好补丁：busy_windows（列表）落到 JSON 字符串列，其余直接 setattr。"""
    if change.operation != "update":
        raise BadRequestError(f"偏好变更 {change.id} 仅支持 update 操作")
    prefs = preferences_service.get_preferences(db)
    snap: dict = {}
    for field, value in payload.items():
        if field == "busy_windows":
            snap["busy_windows_json"] = prefs.busy_windows_json
            prefs.busy_windows_json = json.dumps(value, ensure_ascii=False)
        elif hasattr(prefs, field):
            snap[field] = getattr(prefs, field)
            setattr(prefs, field, value)
    change.before_snapshot = json.dumps(snap, ensure_ascii=False, default=str)


def _apply_series_change(db: Session, change: PendingChange, payload: dict) -> None:
    """接受课表变更：创建 EventSeries + 确定性展开全部 Event（调用方统一 commit）。"""
    if change.operation != "create":
        raise BadRequestError(f"课表变更 {change.id} 仅支持 create 操作")
    data = SeriesProposePayload(**payload)  # 应用前重新校验
    _check_category_for_apply(db, change, data.category_id)
    instances = series_service.expand_patterns(
        data.term_start,
        data.term_end,
        [p.model_dump() for p in data.patterns],
        exclude_dates=set(data.exclude_dates),
        category_id=data.category_id,
    )
    if not instances:
        raise BadRequestError(f"课表变更 {change.id} 展开为 0 节课，无法应用")
    if len(instances) > MAX_SERIES_EVENTS:
        raise BadRequestError(f"课表变更 {change.id} 展开 {len(instances)} 条，超过上限")
    series = EventSeries(
        name=data.series_name,
        description=f"{data.term_start:%Y-%m-%d} ~ {data.term_end:%Y-%m-%d} · AI 导入",
    )
    db.add(series)
    db.flush()  # 拿到 series.id
    for inst in instances:
        db.add(
            Event(
                title=inst["title"],
                description=inst["notes"],
                location=inst["location"],
                category_id=inst["category_id"],
                start_at=inst["start_at"],
                end_at=inst["end_at"],
                series_id=series.id,
                source="agent",
            )
        )
    change.applied_entity_id = series.id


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
                plan_task=snap.get("plan_task"),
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


def _undo_series_change(db: Session, change: PendingChange) -> None:
    """撤销课表导入：删除该 series 下全部日程实例与 series 本身（整组撤销）。"""
    series_id = change.applied_entity_id
    series = db.get(EventSeries, series_id) if series_id is not None else None
    if series is None:
        raise BadRequestError(f"变更 {change.id} 对应的课表批次已不存在，无法撤销")
    for ev in db.scalars(select(Event).where(Event.series_id == series_id)):
        db.delete(ev)
    db.delete(series)


def _undo_preference_change(db: Session, change: PendingChange) -> None:
    before = json.loads(change.before_snapshot or "{}")
    if not before:
        raise BadRequestError(f"偏好变更 {change.id} 缺少快照，无法撤销")
    prefs = preferences_service.get_preferences(db)
    for field, value in before.items():
        setattr(prefs, field, value)


def undo_change(db: Session, change_id: int) -> dict:
    """撤销一条已接受的变更（accepted -> undone），逆向恢复数据。"""
    change = get_change(db, change_id)
    if change.status != "accepted":
        raise BadRequestError(f"变更 {change.id} 状态为 {change.status}，仅已接受的可撤销")
    if change.entity_type == "event":
        _undo_event_change(db, change)
    elif change.entity_type == "series":
        _undo_series_change(db, change)
    elif change.entity_type == "preference":
        _undo_preference_change(db, change)
    elif change.entity_type == "category":
        _undo_category_change(db, change)
    else:
        _undo_todo_change(db, change)
    change.status = "undone"
    change.resolved_at = local_now()
    db.commit()
    return _change_to_read(db, change)


def _undo_category_change(db: Session, change: PendingChange) -> None:
    if change.operation == "create":
        cat = db.get(Category, change.applied_entity_id) if change.applied_entity_id else None
        if cat is None:
            raise BadRequestError(f"变更 {change.id} 创建的分类已不存在，无法撤销")
        db.delete(cat)  # 关联日程的 category_id 由外键 SET NULL
    elif change.operation == "update":
        cat = db.get(Category, change.entity_id)
        if cat is None:
            raise BadRequestError(f"目标分类 {change.entity_id} 已不存在，无法撤销变更 {change.id}")
        snap = json.loads(change.before_snapshot or "{}")
        cat.name = snap.get("name", cat.name)
        cat.color = snap.get("color", cat.color)
