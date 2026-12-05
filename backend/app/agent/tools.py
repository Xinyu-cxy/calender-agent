"""Agent 工具层：JSON Schema 定义 + 执行分发。

Function Calling 的本质：把「有哪些函数可用、参数长什么样」用 JSON Schema
描述给模型；模型不执行代码，只输出「我想调用 X，参数是 Y」的结构化请求，
真正执行的是我们这里的 execute_tool()，结果再喂回给模型。

设计原则：
- 阶段 3 只有只读工具；写入类工具（propose_*）在阶段 4 加入——
  「读随便、写必须确认」（docs/architecture.md 6.2 节）；
- 工具实现只调用 services 层（架构铁律 2）：AI 与人工走同一套业务规则；
- execute_tool 永不抛异常：错误转为 JSON 文本回给模型，让它自己决定
  如何向用户解释（模型看到错误信息往往能修正参数重试）；
- description 写得好坏直接决定模型会不会用、用得对不对——把它当成
  给模型看的 API 文档来写。
"""
import json
from datetime import datetime

from sqlalchemy.orm import Session

from app.models import Event, Todo
from app.services import events as events_service
from app.services import todos as todos_service

# ---- 工具定义（OpenAI function calling 格式）----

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
                    "start": {
                        "type": "string",
                        "description": "范围开始时间，格式 YYYY-MM-DDTHH:MM:SS",
                    },
                    "end": {
                        "type": "string",
                        "description": "结束时间，格式同 start；查某天用 00:00:00~23:59:59",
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


def _query_events(db: Session, args: dict) -> str:
    start = datetime.fromisoformat(args["start"])
    end = datetime.fromisoformat(args["end"])
    items = events_service.list_events(db, start=start, end=end)
    return json.dumps(
        {"count": len(items), "events": [_fmt_event(e) for e in items]},
        ensure_ascii=False,
    )


def _query_todos(db: Session, args: dict) -> str:
    status = args.get("status") or "pending"
    if status not in ("pending", "done", "all"):
        return json.dumps({"error": f"非法的 status 取值: {status}"}, ensure_ascii=False)
    items = todos_service.list_todos(db, status=status)
    return json.dumps(
        {"count": len(items), "todos": [_fmt_todo(t) for t in items]},
        ensure_ascii=False,
    )


_REGISTRY = {
    "query_events": _query_events,
    "query_todos": _query_todos,
}


def execute_tool(db: Session, name: str, arguments_json: str) -> str:
    """执行一次工具调用。永远返回字符串（结果 JSON 或错误 JSON），不抛异常。"""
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
        return handler(db, args)
    except Exception as exc:
        # 把错误喂回模型（例如缺参数/时间格式错），模型通常能自行修正后重试
        return json.dumps({"error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False)
