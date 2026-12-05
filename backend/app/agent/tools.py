"""Agent 工具层：JSON Schema 定义 + 执行分发。

Function Calling 的本质：把「有哪些函数可用、参数长什么样」用 JSON Schema
描述给模型；模型不执行代码，只输出「我想调用 X，参数是 Y」的结构化请求，
真正执行的是我们这里的 execute_tool()，结果再喂回给模型。

工具分两类（「读随便、写必须确认」，docs/architecture.md 6.2 节）：
- 只读工具（query_*）：直接执行，结果回给模型；
- 写入工具（propose_*）：**不直接改数据**，只生成 PendingChange 预览，
  用户在界面上确认后才由 services/changes.py 真正落库。

其他原则：
- 工具实现只调用 services 层（架构铁律 2）：AI 与人工走同一套业务规则；
- execute_tool 永不抛异常：错误转为 JSON 文本回给模型，让它自行修正或如实转告；
- description 是给模型看的 API 文档，质量直接决定调用准确率。
"""
import json
from datetime import datetime

from sqlalchemy.orm import Session

from app.models import Event, Todo
from app.services import changes as changes_service
from app.services import events as events_service
from app.services import todos as todos_service

_TIME_FMT = "格式 YYYY-MM-DDTHH:MM:SS"

# ---- 工具定义（OpenAI function calling 格式）----

_EVENT_CHANGE_ITEM = {
    "type": "object",
    "properties": {
        "operation": {
            "type": "string",
            "enum": ["create", "update", "delete"],
            "description": "create=新建日程; update=修改已有日程; delete=删除日程",
        },
        "event_id": {
            "type": "integer",
            "description": "update/delete 必填：目标日程 id（先查询获取，禁止编造）",
        },
        "title": {"type": "string", "description": "日程标题（create 必填）"},
        "start_at": {"type": "string", "description": f"开始时间，{_TIME_FMT}（create 必填）"},
        "end_at": {"type": "string", "description": f"结束时间，{_TIME_FMT}（create 必填）"},
        "location": {"type": "string", "description": "地点（可选）"},
        "description": {"type": "string", "description": "备注（可选）"},
        "category_id": {"type": "integer", "description": "分类 id（可选，须是已存在的分类）"},
    },
    "required": ["operation"],
}

_TODO_CHANGE_ITEM = {
    "type": "object",
    "properties": {
        "operation": {
            "type": "string",
            "enum": ["create", "update", "delete"],
            "description": "create=新建待办; update=修改; delete=删除",
        },
        "todo_id": {
            "type": "integer",
            "description": "update/delete 必填：目标待办 id（先用 query_todos 查到，禁止编造）",
        },
        "title": {"type": "string", "description": "待办标题（create 必填）"},
        "description": {"type": "string", "description": "详情（可选）"},
        "due_at": {"type": "string", "description": f"截止时间 DDL，{_TIME_FMT}（可选）"},
        "estimate_minutes": {"type": "integer", "description": "预估耗时分钟数（可选）"},
        "status": {
            "type": "string",
            "enum": ["pending", "done"],
            "description": "完成状态（update 时可用于标记完成/未完成）",
        },
    },
    "required": ["operation"],
}

TOOLS_SCHEMA: list[dict] = [
    {
        "type": "function",
        "function": {
            "name": "query_events",
            "description": (
                "查询用户在指定时间范围内的日程（课程、会议、个人安排等）。"
                "凡是涉及用户'有什么安排/有没有空/某天要做什么'的问题，都应先调用此工具。"
                "返回按开始时间排序的日程列表。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "start": {"type": "string", "description": f"范围开始时间，{_TIME_FMT}"},
                    "end": {
                        "type": "string",
                        "description": f"范围结束时间，{_TIME_FMT}；查某天用 00:00:00~23:59:59",
                    },
                },
                "required": ["start", "end"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_todos",
            "description": "查询用户的待办事项清单（含截止日期 DDL、预估耗时），可按完成状态过滤。",
            "parameters": {
                "type": "object",
                "properties": {
                    "status": {
                        "type": "string",
                        "enum": ["pending", "done", "all"],
                        "description": "状态过滤：pending=未完成（默认），done=已完成，all=全部",
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_event_changes",
            "description": (
                "提议一批日程变更（新建/修改/删除）。注意：这只是生成【待确认预览】，"
                "不会立即生效——用户会在日历上看到虚线预览块，确认后才真正写入。"
                "修改/删除前必须先用 query_events 查到目标日程的真实 id。"
                "调用成功后应告知用户已生成预览、请在日历或变更卡片中确认，不要说已完成。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "changes": {
                        "type": "array",
                        "items": _EVENT_CHANGE_ITEM,
                        "description": "变更列表，一次调用可包含多条（如批量导入课表）",
                    },
                },
                "required": ["changes"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_todo_changes",
            "description": (
                "提议一批待办变更（新建/修改/删除/标记完成）。同样只生成【待确认预览】，"
                "用户确认后才生效。修改/删除前先用 query_todos 查到真实 id。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "changes": {
                        "type": "array",
                        "items": _TODO_CHANGE_ITEM,
                        "description": "变更列表，一次可多条（如把一段杂乱想法拆成多条待办）",
                    },
                },
                "required": ["changes"],
            },
        },
    },
]


# ---- 工具实现（只调 service 层，返回紧凑 JSON 字符串）----


def _fmt_event(e: Event) -> dict:
    return {
        "id": e.id,
        "title": e.title,
        "start": e.start_at.strftime("%Y-%m-%d %H:%M"),
        "end": e.end_at.strftime("%H:%M"),
        "location": e.location or None,
        "category": e.category.name if e.category else None,
    }


def _fmt_todo(t: Todo) -> dict:
    return {
        "id": t.id,
        "title": t.title,
        "due": t.due_at.strftime("%Y-%m-%d %H:%M") if t.due_at else None,
        "status": t.status,
        "estimate_minutes": t.estimate_minutes,
    }


def _query_events(db: Session, args: dict, context: dict | None = None) -> str:
    start = datetime.fromisoformat(args["start"])
    end = datetime.fromisoformat(args["end"])
    items = events_service.list_events(db, start=start, end=end)
    return json.dumps(
        {"count": len(items), "events": [_fmt_event(e) for e in items]},
        ensure_ascii=False,
    )


def _query_todos(db: Session, args: dict, context: dict | None = None) -> str:
    status = args.get("status") or "pending"
    if status not in ("pending", "done", "all"):
        return json.dumps({"error": f"非法的 status 取值: {status}"}, ensure_ascii=False)
    items = todos_service.list_todos(db, status=status)
    return json.dumps(
        {"count": len(items), "todos": [_fmt_todo(t) for t in items]},
        ensure_ascii=False,
    )


def _propose_event_changes(db: Session, args: dict, context: dict | None = None) -> str:
    changes = args.get("changes")
    if not isinstance(changes, list) or not changes:
        return json.dumps({"error": "changes 必须是非空数组"}, ensure_ascii=False)
    result = changes_service.propose_event_changes(
        db, changes, conversation_id=(context or {}).get("conversation_id")
    )
    return json.dumps(result, ensure_ascii=False)


def _propose_todo_changes(db: Session, args: dict, context: dict | None = None) -> str:
    changes = args.get("changes")
    if not isinstance(changes, list) or not changes:
        return json.dumps({"error": "changes 必须是非空数组"}, ensure_ascii=False)
    result = changes_service.propose_todo_changes(
        db, changes, conversation_id=(context or {}).get("conversation_id")
    )
    return json.dumps(result, ensure_ascii=False)


_REGISTRY = {
    "query_events": _query_events,
    "query_todos": _query_todos,
    "propose_event_changes": _propose_event_changes,
    "propose_todo_changes": _propose_todo_changes,
}


def execute_tool(db: Session, name: str, arguments_json: str, context: dict | None = None) -> str:
    """执行一次工具调用。永远返回字符串（结果 JSON 或错误 JSON），不抛异常。

    context 携带请求级上下文（当前为 conversation_id，写入类工具用它标记变更来源）。
    """
    handler = _REGISTRY.get(name)
    if handler is None:
        return json.dumps({"error": f"未知工具: {name}"}, ensure_ascii=False)
    try:
        args = json.loads(arguments_json) if arguments_json else {}
    except json.JSONDecodeError:
        return json.dumps(
            {"error": "工具参数不是合法 JSON，请重新生成完整参数", "raw": arguments_json},
            ensure_ascii=False,
        )
    try:
        return handler(db, args, context)
    except Exception as exc:
        # 把错误喂回模型（例如缺参数/时间格式错），模型通常能自行修正后重试
        return json.dumps({"error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False)
