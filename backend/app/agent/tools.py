"""Agent 工具层：JSON Schema 定义 + 执行分发。

Function Calling 的本质：把「有哪些函数可用、参数长什么样」用 JSON Schema
描述给模型；模型不执行代码，只输出「我想调用 X，参数是 Y」的结构化请求，
真正执行的是我们这里的 execute_tool()，结果再喂回给模型。

工具分三类（「读随便、问清楚、写必须确认」，docs/architecture.md 6.2 节）：
- 只读工具（query_* / check_time_conflicts）：直接执行，结果回给模型；
- 交互工具（ask_user）：向用户提澄清问题（前端渲染成可点选选项卡片），
  调用后本轮结束，用户的回答作为下一条消息回来；
- 写入工具（propose_*）：**不直接改数据**，只生成 PendingChange 预览，
  用户在界面上确认后才由 services/changes.py 真正落库。

其他原则：
- 工具实现只调用 services 层（架构铁律 2）：AI 与人工走同一套业务规则；
- execute_tool 永不抛异常：错误转为 JSON 文本回给模型，让它自行修正或如实转告；
- description 是给模型看的 API 文档，质量直接决定调用准确率。
"""
import json
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent import vision
from app.models import Category, Event, Todo
from app.services import changes as changes_service
from app.services import conflicts as conflicts_service
from app.services import documents as documents_service
from app.services import events as events_service
from app.services import planning as planning_service
from app.services import preferences as preferences_service
from app.services import statistics as statistics_service
from app.services import todos as todos_service
from app.services import uploads as uploads_service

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
        "category_id": {
            "type": "integer",
            "description": "分类 id（可选，须是已存在的分类；无分类时省略或传 null，勿传 0）",
        },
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
            "name": "query_categories",
            "description": (
                "查询用户已有的全部分类（id/名称/颜色）。给日程挂分类、或判断是否需要"
                "新建分类之前先调用本工具。"
            ),
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_category_changes",
            "description": (
                "提议分类变更：create=新建分类（name+颜色#RRGGBB）、update=改名/改色"
                "（需 category_id）。生成待确认预览，用户确认后生效。"
                "用户提到新分类、或现有分类都不合适时使用；颜色按语义选一个协调的色值。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "changes": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "operation": {
                                    "type": "string",
                                    "enum": ["create", "update"],
                                    "description": "create=新建 / update=改名改色",
                                },
                                "category_id": {
                                    "type": "integer",
                                    "description": "update 必填：目标分类 id",
                                },
                                "name": {"type": "string", "description": "分类名称"},
                                "color": {"type": "string", "description": "颜色 #RRGGBB"},
                            },
                            "required": ["operation", "name"],
                        },
                    },
                },
                "required": ["changes"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "analyze_image",
            "description": (
                "分析用户上传的图片（课表、会议通知、活动海报、聊天截图等），"
                "提取日程信息，返回结构化 JSON：image_type（timetable=周课表/notice=通知等）、"
                "events 列表、term_hint（学期起止线索）、uncertain（不确定的信息）。"
                "用户消息附带图片时必须先调用本工具再决定下一步。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "image_id": {"type": "integer", "description": "图片 id（用户消息中给出）"},
                },
                "required": ["image_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "analyze_document",
            "description": (
                "解析用户上传的 PDF 文档（作业/讲义/报告），返回确定性事实："
                "页数、疑似题目数、文本摘录。你需要基于这些事实估算完成总耗时（分钟），"
                "估算依据要向用户说明。PDF 附件必须先调用本工具。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "upload_id": {"type": "integer", "description": "附件 id（用户消息中给出）"},
                },
                "required": ["upload_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "scan_free_slots",
            "description": (
                "扫描时间范围内的空闲窗口（自动避开已有日程，并遵守用户的睡眠/午休等偏好）。"
                "适合回答「我什么时候有空」「哪天最闲」，或排期前的前置检查。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "start": {"type": "string", "description": f"范围开始时间，{_TIME_FMT}"},
                    "end": {"type": "string", "description": f"范围结束时间，{_TIME_FMT}"},
                },
                "required": ["start", "end"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_preferences",
            "description": (
                "读取用户当前的学习偏好（睡眠时间、每日学习上限、学习块时长范围、"
                "固定占用窗口如午休）。用户询问或你想确认偏好时调用。"
            ),
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_statistics",
            "description": (
                "统计复盘：聚合时间范围内的日程时长（按分类/按天/按来源）、"
                "每日空闲分钟数（遵守睡眠偏好口径）、待办完成情况，可按关键词过滤。"
                "凡「花了多少时间」「哪天最闲」「完成了几件事」类问题必须调用本工具，"
                "回答中的数字必须原样引用工具结果，严禁心算。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "start": {"type": "string", "description": f"统计开始时间，{_TIME_FMT}"},
                    "end": {"type": "string", "description": f"统计结束时间，{_TIME_FMT}"},
                    "keyword": {
                        "type": "string",
                        "description": "只统计标题/备注包含该关键词的日程（可选，如「作业」）",
                    },
                },
                "required": ["start", "end"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_time_conflicts",
            "description": (
                "检查某时间段与现有日程是否冲突，冲突时返回按距离排序的空闲替代时段。"
                "创建日程、或修改日程时间之前应先调用；若有冲突，"
                "用 ask_user 让用户在「替代时段 / 保持重叠 / 另定时间」中选择，不要替用户决定。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "start": {"type": "string", "description": f"开始时间，{_TIME_FMT}"},
                    "end": {"type": "string", "description": f"结束时间，{_TIME_FMT}"},
                    "event_id": {
                        "type": "integer",
                        "description": "修改已有日程时传其 id（冲突计算会排除它自己）",
                    },
                },
                "required": ["start", "end"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ask_user",
            "description": (
                "当关键信息不足（如完全没有时间线索、指代不明）、或需要用户在多个方案中"
                "做选择时，提出一个澄清问题。界面会渲染成可点选的选项卡片。"
                "调用后应立即结束本轮回复，等待用户下一条消息，严禁自问自答或替用户决定。"
                "一次只问一个问题。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {"type": "string", "description": "要问用户的问题，简洁明确"},
                    "options": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "可点选的选项（2-6 个，如候选时间段）；开放式问题可省略",
                    },
                },
                "required": ["question"],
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
            "name": "propose_series_events",
            "description": (
                "提议整批重复日程（如整学期课表）：给出学期起止日期 + 每周模式，"
                "由系统确定性展开为具体日程（自动处理单双周），整组作为一个待确认预览。"
                "调用前必须先确认 term_start（学期第一周周一）、term_end；"
                "缺少时用 ask_user 询问，不要猜。校历/图片中识别出的单日停课或放假"
                "（运动会、节假日调休等）必须放入 exclude_dates 由系统展开时自动跳过，"
                "严禁导入后再让用户手动删除。生成的是【待确认预览】，用户确认后整组写入。"
                "可选 category_id 必须来自 query_categories 的真实结果；"
                "省略 category_id 时保持未分类，不会自动套用任何分类。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "series_name": {
                        "type": "string",
                        "description": "这批日程的名称，如「2026秋季学期课表」",
                    },
                    "term_start": {
                        "type": "string",
                        "description": "学期第一周周一，格式 YYYY-MM-DD",
                    },
                    "term_end": {"type": "string", "description": "学期结束日期，格式 YYYY-MM-DD"},
                    "category_id": {
                        "type": "integer",
                        "description": "整批课程的分类 ID；必须是 query_categories 返回的真实 ID",
                    },
                    "patterns": {
                        "type": "array",
                        "description": "每周重复模式列表",
                        "items": {
                            "type": "object",
                            "properties": {
                                "title": {"type": "string", "description": "课程/活动名称"},
                                "weekday": {
                                    "type": "integer",
                                    "description": "星期几：1=周一 ... 7=周日",
                                },
                                "start_time": {"type": "string", "description": "开始时间 HH:MM"},
                                "end_time": {"type": "string", "description": "结束时间 HH:MM"},
                                "location": {"type": "string", "description": "地点（可选）"},
                                "weeks_parity": {
                                    "type": "string",
                                    "enum": ["all", "odd", "even"],
                                    "description": "全周=all（默认）、单周=odd、双周=even",
                                },
                                "notes": {"type": "string", "description": "备注（可选）"},
                            },
                            "required": ["title", "weekday", "start_time", "end_time"],
                        },
                    },
                    "exclude_dates": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": (
                            "整天跳过的具体日期列表，格式 YYYY-MM-DD。"
                            "校历/图片/用户提到的单日停课或放假（如运动会当天、"
                            "节假日调休）必须填这里，展开课表时自动跳过这些日期"
                        ),
                    },
                },
                "required": ["series_name", "term_start", "term_end", "patterns"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_preferences",
            "description": (
                "提议更新用户的学习偏好（生成待确认变更，用户确认后生效）。"
                "当用户表达长期习惯时使用，如「晚上10点后别安排学习」→ sleep_start=22:00；"
                "「中午12点到2点午休」→ busy_windows；"
                "「周末每天最多学4小时」→ weekend_max_minutes=240。"
                "只传用户明确提到的字段，时间用 HH:MM 格式。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "sleep_start": {
                        "type": "string", "description": "最晚学习时间 HH:MM，此后不排学习",
                    },
                    "sleep_end": {
                        "type": "string", "description": "最早学习时间 HH:MM，此前不排学习",
                    },
                    "daily_max_minutes": {
                        "type": "integer", "description": "每日学习上限（分钟）",
                    },
                    "weekend_max_minutes": {
                        "type": "integer", "description": "周末每日学习上限（分钟）",
                    },
                    "block_min_minutes": {
                        "type": "integer", "description": "单个学习块最短（分钟）",
                    },
                    "block_max_minutes": {
                        "type": "integer", "description": "单个学习块最长（分钟）",
                    },
                    "busy_windows": {
                        "type": "array",
                        "description": "每日固定占用窗口（整体覆盖式更新）",
                        "items": {
                            "type": "object",
                            "properties": {
                                "start": {"type": "string", "description": "HH:MM"},
                                "end": {"type": "string", "description": "HH:MM"},
                                "label": {"type": "string", "description": "用途，如午休"},
                            },
                            "required": ["start", "end"],
                        },
                    },
                    "notes": {"type": "string", "description": "其他自然语言偏好备注"},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_study_plan",
            "description": (
                "为有截止时间的任务生成学习计划：系统按 total_minutes 与 deadline 自动扫描空闲、"
                "避开已有日程、遵守用户偏好（睡眠/午休/每日上限），拆成多个学习块，"
                "批量生成待确认的日程预览。total_minutes 由你根据 analyze_document 的事实估算。"
                "空闲不足时返回 feasible=false，此时如实告知用户差距并建议延长 DDL/减量/调偏好。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "task_title": {"type": "string", "description": "任务名，如「数据结构作业3」"},
                    "total_minutes": {
                        "type": "integer",
                        "description": "你估算的总耗时（分钟），需向用户说明估算依据",
                    },
                    "deadline": {
                        "type": "string",
                        "description": f"截止时间，{_TIME_FMT}（如「12月14日前」= 12-14T23:59:59）",
                    },
                },
                "required": ["task_title", "total_minutes", "deadline"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_reschedule",
            "description": (
                "动态重排（用户说「今天没完成/顺延一下/重新安排」时使用）："
                "把指定日期的 AI 学习块整体顺延到之后的空闲时间，保证在原 DDL 前完成。"
                "只动 AI 规划的学习块，课表和用户手动日程不受影响。"
                "生成一批待确认变更（删旧块+建新块），提醒用户「全部接受」原子生效；"
                "排不下时返回 feasible=false，如实告知并给建议。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "date": {
                        "type": "string",
                        "description": "重排哪一天的学习块，YYYY-MM-DD；不传默认今天",
                    },
                    "deadline": {
                        "type": "string",
                        "description": "最终截止时间（可选）；不传则自动沿用原计划的 DDL",
                    },
                    "title_filter": {
                        "type": "string",
                        "description": "只重排任务名含该关键词的学习块（可选）",
                    },
                },
                "required": [],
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
        "plan_task": e.plan_task,  # 非空 = AI 学习块（可被 propose_reschedule 重排）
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


def _query_categories(db: Session, args: dict, context: dict | None = None) -> str:
    cats = list(db.scalars(select(Category).order_by(Category.id)))
    return json.dumps(
        {
            "count": len(cats),
            "categories": [{"id": c.id, "name": c.name, "color": c.color} for c in cats],
        },
        ensure_ascii=False,
    )


def _propose_category_changes(db: Session, args: dict, context: dict | None = None) -> str:
    changes = args.get("changes")
    if not isinstance(changes, list) or not changes:
        return json.dumps({"error": "changes 必须是非空数组"}, ensure_ascii=False)
    result = changes_service.propose_category_changes(
        db,
        changes,
        conversation_id=(context or {}).get("conversation_id"),
        source_message_id=(context or {}).get("source_message_id"),
    )
    return json.dumps(result, ensure_ascii=False)


def _analyze_image(db: Session, args: dict, context: dict | None = None) -> str:
    image_id = args.get("image_id")
    if image_id is None:
        return json.dumps({"error": "缺少 image_id"}, ensure_ascii=False)
    upload = uploads_service.get_upload_or_none(db, int(image_id))
    if upload is None:
        return json.dumps({"error": f"图片 {image_id} 不存在"}, ensure_ascii=False)
    # 视觉模型调用与解析都在 agent/vision.py；失败返回 {"error": ...} 不抛异常
    result = vision.extract_schedule(upload.path, upload.content_type)
    return json.dumps(result, ensure_ascii=False)


def _analyze_document(db: Session, args: dict, context: dict | None = None) -> str:
    upload_id = args.get("upload_id")
    if upload_id is None:
        return json.dumps({"error": "缺少 upload_id"}, ensure_ascii=False)
    upload = uploads_service.get_upload_or_none(db, int(upload_id))
    if upload is None:
        return json.dumps({"error": f"附件 {upload_id} 不存在"}, ensure_ascii=False)
    if upload.content_type != "application/pdf":
        return json.dumps(
            {"error": "该附件不是 PDF；图片请改用 analyze_image 工具"}, ensure_ascii=False
        )
    facts = documents_service.extract_pdf_facts(upload.path)
    facts["upload_id"] = upload.id
    facts["hint"] = (
        "请基于页数/题目数/摘录估算完成总耗时（分钟），估算宁可保守并说明依据；"
        "随后调用 propose_study_plan 生成学习计划。"
        "chars=0 说明是扫描版无法读取文本，需如实告知用户。"
    )
    return json.dumps(facts, ensure_ascii=False)


def _scan_free_slots(db: Session, args: dict, context: dict | None = None) -> str:
    start = datetime.fromisoformat(args["start"])
    end = datetime.fromisoformat(args["end"])
    windows = planning_service.scan_free_slots(db, start, end)
    return json.dumps(
        {
            "count": len(windows),
            "total_minutes": sum(w["minutes"] for w in windows),
            "windows": windows[:40],  # 控制回填给模型的体积
        },
        ensure_ascii=False,
    )


def _get_preferences(db: Session, args: dict, context: dict | None = None) -> str:
    return json.dumps(
        preferences_service.to_dict(preferences_service.get_preferences(db)), ensure_ascii=False
    )


def _get_statistics(db: Session, args: dict, context: dict | None = None) -> str:
    start = datetime.fromisoformat(args["start"])
    end = datetime.fromisoformat(args["end"])
    keyword = args.get("keyword") or None
    stats = statistics_service.compute_statistics(db, start, end, keyword=keyword)
    return json.dumps(stats, ensure_ascii=False)


def _check_time_conflicts(db: Session, args: dict, context: dict | None = None) -> str:
    start = datetime.fromisoformat(args["start"])
    end = datetime.fromisoformat(args["end"])
    if end <= start:
        return json.dumps({"error": "end 必须晚于 start"}, ensure_ascii=False)
    exclude = args.get("event_id")
    conflicts = conflicts_service.find_conflicts(db, start, end, exclude_event_id=exclude)
    suggestions = (
        conflicts_service.suggest_alternative_slots(db, start, end, exclude_event_id=exclude)
        if conflicts
        else []
    )
    return json.dumps(
        {
            "has_conflict": bool(conflicts),
            "conflicts": [_fmt_event(e) for e in conflicts],
            "suggestions": [
                {
                    "start": s["start"].strftime("%Y-%m-%d %H:%M"),
                    "end": s["end"].strftime("%Y-%m-%d %H:%M"),
                }
                for s in suggestions
            ],
        },
        ensure_ascii=False,
    )


def _ask_user(db: Session, args: dict, context: dict | None = None) -> str:
    """澄清提问：不查库不改库，把问题结构化后由循环转成 SSE ask_user 事件。"""
    question = str(args.get("question") or "").strip()
    if not question:
        return json.dumps({"error": "question 不能为空"}, ensure_ascii=False)
    options = args.get("options") or []
    if not isinstance(options, list) or not all(isinstance(o, str) for o in options):
        return json.dumps({"error": "options 必须是字符串数组"}, ensure_ascii=False)
    options = [o.strip() for o in options[:6] if o.strip()]
    return json.dumps(
        {
            "asked": True,
            "question": question,
            "options": options,
            "note": "问题已展示给用户。请立即用一句话结束本轮，等待用户回复，不要再调用任何工具。",
        },
        ensure_ascii=False,
    )


def _propose_event_changes(db: Session, args: dict, context: dict | None = None) -> str:
    changes = args.get("changes")
    if not isinstance(changes, list) or not changes:
        return json.dumps({"error": "changes 必须是非空数组"}, ensure_ascii=False)
    result = changes_service.propose_event_changes(
        db,
        changes,
        conversation_id=(context or {}).get("conversation_id"),
        source_message_id=(context or {}).get("source_message_id"),
    )
    return json.dumps(result, ensure_ascii=False)


def _propose_todo_changes(db: Session, args: dict, context: dict | None = None) -> str:
    changes = args.get("changes")
    if not isinstance(changes, list) or not changes:
        return json.dumps({"error": "changes 必须是非空数组"}, ensure_ascii=False)
    result = changes_service.propose_todo_changes(
        db,
        changes,
        conversation_id=(context or {}).get("conversation_id"),
        source_message_id=(context or {}).get("source_message_id"),
    )
    return json.dumps(result, ensure_ascii=False)


def _propose_series_events(db: Session, args: dict, context: dict | None = None) -> str:
    result = changes_service.propose_series(
        db,
        args,
        conversation_id=(context or {}).get("conversation_id"),
        source_message_id=(context or {}).get("source_message_id"),
    )
    return json.dumps(result, ensure_ascii=False)


def _propose_preferences(db: Session, args: dict, context: dict | None = None) -> str:
    patch = {k: v for k, v in args.items() if v is not None}
    result = changes_service.propose_preferences(
        db,
        patch,
        conversation_id=(context or {}).get("conversation_id"),
        source_message_id=(context or {}).get("source_message_id"),
    )
    return json.dumps(result, ensure_ascii=False)


def _propose_study_plan(db: Session, args: dict, context: dict | None = None) -> str:
    result = changes_service.propose_study_plan(
        db,
        args,
        conversation_id=(context or {}).get("conversation_id"),
        source_message_id=(context or {}).get("source_message_id"),
    )
    return json.dumps(result, ensure_ascii=False)


def _propose_reschedule(db: Session, args: dict, context: dict | None = None) -> str:
    result = changes_service.propose_reschedule(
        db,
        args,
        conversation_id=(context or {}).get("conversation_id"),
        source_message_id=(context or {}).get("source_message_id"),
    )
    return json.dumps(result, ensure_ascii=False)


_REGISTRY = {
    "query_events": _query_events,
    "query_todos": _query_todos,
    "query_categories": _query_categories,
    "propose_category_changes": _propose_category_changes,
    "analyze_image": _analyze_image,
    "analyze_document": _analyze_document,
    "scan_free_slots": _scan_free_slots,
    "get_preferences": _get_preferences,
    "get_statistics": _get_statistics,
    "check_time_conflicts": _check_time_conflicts,
    "ask_user": _ask_user,
    "propose_event_changes": _propose_event_changes,
    "propose_todo_changes": _propose_todo_changes,
    "propose_series_events": _propose_series_events,
    "propose_preferences": _propose_preferences,
    "propose_study_plan": _propose_study_plan,
    "propose_reschedule": _propose_reschedule,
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
