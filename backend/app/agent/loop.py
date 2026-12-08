"""Agent 循环：整个项目的心脏 ⭐

一轮对话的流程：
    用户消息
      → [LLM 流式推理 → 有工具调用? → 执行工具 → 结果回填 → 再次 LLM ...]（循环）
      → 无工具调用 = 最终回复 → 本轮结束
这个「模型 → 工具 → 模型」循环就是 Agent 的本质（docs/architecture.md 6.1 节）。

工程要点：
1. 本函数是**同步生成器**，逐段 yield SSE 格式字符串。FastAPI StreamingResponse
   会自动把同步生成器放线程池执行，因此内部可以安全使用同步 OpenAI 客户端
   与同步 SQLAlchemy Session，不必混用 async。
2. 不复用请求级 Depends(get_db) 的会话——它的生命周期与流式响应不同步；
   生成器内部通过 session_factory 自开会话并在 finally 关闭
   （session_factory 是模块级变量，测试可 monkeypatch 成内存库）。
3. 流式响应中 tool_calls 是**碎片化**到达的：id/name 在第一片、arguments
   被拆成多片，必须按 delta.tool_calls[i].index 累积拼接后再解析。
4. MAX_TOOL_ROUNDS 防失控：模型理论上可能无限循环调用工具，硬性封顶。
"""
import json
import time
from collections.abc import Generator, Iterator

from openai import OpenAIError
from sqlalchemy import select

from app.agent import llm, prompts, tools
from app.db.session import SessionLocal
from app.models import PendingChange
from app.services import changes as changes_service
from app.services import chat as chat_service

MAX_TOOL_ROUNDS = 8  # 单轮对话最多允许的工具调用轮数

# 会话工厂：测试通过 monkeypatch 替换为内存库 sessionmaker
session_factory = SessionLocal


def _sse(event: str, data: dict) -> str:
    """组装一条 SSE 报文：event 行 + data 行 + 空行（报文结束符）。"""
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _tool_call_message(call: dict) -> dict:
    """把累积好的工具调用转为 OpenAI assistant 消息里的 tool_calls 元素。"""
    return {
        "id": call["id"],
        "type": "function",
        "function": {"name": call["name"], "arguments": call["arguments"]},
    }


def _summarize(tool_name: str, result_json: str) -> str:
    """给前端一句人类可读的执行摘要（如「查到 3 条日程」）。"""
    try:
        data = json.loads(result_json)
    except json.JSONDecodeError:
        return "执行完成"
    if isinstance(data, dict) and "error" in data:
        return f"失败：{data['error']}"
    resolution = data.get("user_resolution", {}).get("decision")
    if resolution == "accepted":
        return "用户已接受变更"
    if resolution == "rejected":
        return "用户已拒绝变更"
    if resolution == "undone":
        return "用户已撤销变更"
    if resolution == "mixed":
        return "用户已处理变更"
    if tool_name == "query_events":
        return f"查到 {data.get('count', 0)} 条日程"
    if tool_name == "query_todos":
        return f"查到 {data.get('count', 0)} 条待办"
    if tool_name == "check_time_conflicts":
        if data.get("has_conflict"):
            return (
                f"发现 {len(data.get('conflicts') or [])} 个冲突，"
                f"{len(data.get('suggestions') or [])} 个替代时段"
            )
        return "该时段空闲"
    if tool_name == "ask_user":
        return "已向用户提问" if data.get("asked") else "执行完成"
    if tool_name == "analyze_image":
        if not isinstance(data, dict):
            return "识别完成"
        kind = data.get("image_type", "other")
        n = len(data.get("events") or [])
        return f"识别为{kind}，提取到 {n} 条信息"
    if tool_name == "analyze_document":
        return f"解析文档：{data.get('pages', '?')} 页，疑似 {data.get('question_count', 0)} 题"
    if tool_name == "query_categories":
        return f"查到 {data.get('count', 0)} 个分类"
    if tool_name == "scan_free_slots":
        return f"找到 {data.get('count', 0)} 段空闲（共 {data.get('total_minutes', 0)} 分钟）"
    if tool_name == "get_preferences":
        return "已读取学习偏好"
    if tool_name == "get_statistics":
        return (
            f"统计完成：{data.get('event_count', 0)} 条日程，"
            f"共 {data.get('total_busy_minutes', 0)} 分钟"
        )
    if tool_name == "propose_series_events":
        if data.get("auto_apply_error"):
            return str(data["auto_apply_error"])
        if data.get("errors"):
            return f"课表提议失败：{data['errors'][0].get('error', '参数无效')}"
        category = f"，分类：{data['category_name']}" if data.get("category_name") else ""
        if data.get("auto_applied"):
            return f"课表已自动导入 {data.get('instance_count', 0)} 节课{category}（可撤销）"
        if data.get("instance_count"):
            return f"生成课表预览（{data['instance_count']} 节课{category}），待用户确认"
        return "已生成课表预览，待用户确认"
    if tool_name == "propose_study_plan" and data.get("feasible") is False:
        return (
            f"空闲不足未生成计划（可排 {data.get('planned_minutes', 0)} / "
            f"需 {data.get('total_minutes', 0)} 分钟）"
        )
    if tool_name == "propose_reschedule":
        if data.get("feasible") is False and not data.get("change_ids"):
            return "空闲不足，未生成重排方案"
        if data.get("change_ids"):
            groups = data.get("groups") or []
            n_new = sum(g.get("new_blocks", 0) for g in groups)
            return f"生成重排方案（{n_new} 个新学习块），待用户确认"
    if tool_name.startswith("propose_"):
        if data.get("auto_applied"):
            return f"已自动应用 {data.get('proposed', 0)} 条变更（可撤销）"
        if data.get("auto_apply_error"):
            return str(data["auto_apply_error"])
        proposed = data.get("proposed", 0)
        errors = len(data.get("errors") or [])
        summary = f"生成 {proposed} 条变更提议"
        if errors:
            summary += f"（{errors} 条失败）"
        if data.get("conflicts"):
            summary += f"，其中 {len(data['conflicts'])} 条与现有日程冲突"
        return summary + "，待用户确认"
    return "执行完成"


def _exc_detail(exc: Exception) -> str:
    """提取可读的错误信息，永远返回非空字符串。

    教训（真实事故）：不能盲目 getattr(exc, "detail")——SQLAlchemy 的
    IntegrityError.detail 是个 list（空时为 []），曾把错误渲染成
    「自动应用失败：[]」，模型和用户都无从排查。只认非空字符串，
    否则退化为「异常类型: 消息」并截断，防止 SSE 报文过长。
    """
    detail = getattr(exc, "detail", None)
    if isinstance(detail, str) and detail.strip():
        return detail[:500]
    return f"{type(exc).__name__}: {exc}"[:500]


def _auto_apply(db, change_ids: list[int], result_json: str) -> tuple[str, bool]:
    """自动模式：立即接受刚提议的变更（同一事务，失败整批回滚）。

    返回 (更新后的结果 JSON, 是否成功)。成功时给结果加 auto_applied 标记——
    这份结果会喂回模型，模型据此把措辞从「请确认」改为「已完成」。
    """
    obj = json.loads(result_json)
    try:
        changes_service.accept_all(db, ids=change_ids)
    except Exception as exc:
        obj["auto_apply_error"] = f"自动应用失败：{_exc_detail(exc)}"
        return json.dumps(obj, ensure_ascii=False), False
    obj["auto_applied"] = True
    return json.dumps(obj, ensure_ascii=False), True


def _wait_for_change_resolution(
    db, change_ids: list[int]
) -> Generator[str, None, dict[int, str]]:
    """等待用户处理本轮提议，并用 SSE 心跳保持连接。"""
    while True:
        db.expire_all()
        rows = db.execute(
            select(PendingChange.id, PendingChange.status).where(
                PendingChange.id.in_(change_ids)
            )
        ).all()
        statuses = {change_id: status for change_id, status in rows}
        if len(statuses) != len(change_ids):
            raise RuntimeError("等待确认的变更已不存在，无法继续对话")
        if all(status != "pending" for status in statuses.values()):
            return statuses
        yield _sse("changes_waiting", {"change_ids": change_ids})
        time.sleep(0.5)


def _record_user_resolution(result_json: str, statuses: dict[int, str]) -> str:
    """把接受/拒绝结果回填给模型，避免模型误称仍待确认或已经应用。"""
    data = json.loads(result_json)
    values = list(statuses.values())
    if all(status == "accepted" for status in values):
        decision = "accepted"
    elif all(status == "rejected" for status in values):
        decision = "rejected"
    elif all(status == "undone" for status in values):
        decision = "undone"
    else:
        decision = "mixed"
    data["user_resolution"] = {
        "decision": decision,
        "statuses": [{"change_id": change_id, "status": status}
                     for change_id, status in statuses.items()],
    }
    return json.dumps(data, ensure_ascii=False)


def agent_stream(
    conversation_id: int | None,
    user_text: str,
    auto_mode: bool = False,
    image_ids: list[int] | None = None,
) -> Iterator[str]:
    """执行一轮 Agent 对话，流式产出 SSE 事件。

    auto_mode=False（默认，确认模式）：提议后等待用户接受/拒绝，再生成最终回复；
    auto_mode=True（自动模式）：提议后立即由系统接受（changes_applied），
    变更记录仍保留、可撤销——自动模式只是把「人点接受」换成「系统接受」。

    事件类型（前端 CopilotPanel 消费）：
    - conversation:     {conversation_id}        会话已就绪（新建时前端保存 id）
    - message_delta:    {text}                   助手回复文本增量（逐字渲染）
    - tool_call:        {status, tool, call_id, summary?}  工具调用开始/结束
    - changes_proposed: {change_ids, count}      生成待确认变更（确认模式，等待用户选择）
    - changes_waiting:  {change_ids}             保持确认中的 SSE 连接
    - changes_applied:  {change_ids, count}      变更已自动应用（自动模式）
    - ask_user:         {question, options}      澄清问题（前端渲染选项卡片）
    - error:            {message}                可展示给用户的错误
    - done:             {conversation_id}        本轮正常结束
    """
    db = session_factory()
    try:
        # 1) 会话就绪 + 持久化用户消息
        try:
            conv = chat_service.get_or_create_conversation(db, conversation_id, user_text)
        except Exception as exc:
            yield _sse("error", {"message": f"会话不可用：{exc}"})
            return
        yield _sse("conversation", {"conversation_id": conv.id})
        user_message = chat_service.add_message(
            db,
            conv.id,
            "user",
            content=user_text,
            image_ids_json=json.dumps(image_ids) if image_ids else None,
        )

        # 2) 组装上下文：系统提示词（含工作模式）+ 完整历史转录（LLM 的"记忆"=重发历史）。
        #    带图片时 to_llm_messages 会在用户文本后追加附件注记（引导模型调 analyze_image）。
        messages: list[dict] = [
            {"role": "system", "content": prompts.build_system_prompt(auto_mode=auto_mode)}
        ]
        messages += chat_service.to_llm_messages(db, chat_service.list_messages(db, conv.id))

        # 3) 取 LLM 客户端（未配置 Key 时给出可操作的指引）
        try:
            client = llm.get_llm_client()
        except llm.LLMNotConfiguredError as exc:
            yield _sse("error", {"message": str(exc)})
            return
        model = llm.get_model()

        # 4) Agent 循环
        for _round in range(MAX_TOOL_ROUNDS):
            text = ""
            tool_calls: dict[int, dict] = {}  # index -> {id, name, arguments}

            try:
                stream = client.chat.completions.create(
                    model=model,
                    messages=messages,
                    tools=tools.TOOLS_SCHEMA,
                    stream=True,
                )
                for chunk in stream:
                    if not chunk.choices:
                        continue
                    delta = chunk.choices[0].delta
                    if delta is None:
                        continue
                    if delta.content:
                        text += delta.content
                        yield _sse("message_delta", {"text": delta.content})
                    # 工具调用碎片按 index 累积拼接
                    for frag in delta.tool_calls or []:
                        acc = tool_calls.setdefault(
                            frag.index, {"id": "", "name": "", "arguments": ""}
                        )
                        if frag.id:
                            acc["id"] = frag.id
                        if frag.function and frag.function.name:
                            acc["name"] += frag.function.name
                        if frag.function and frag.function.arguments:
                            acc["arguments"] += frag.function.arguments
            except OpenAIError as exc:
                yield _sse("error", {"message": f"LLM 服务调用失败：{exc}"})
                return
            except Exception as exc:
                yield _sse("error", {"message": f"对话处理异常：{type(exc).__name__}: {exc}"})
                return

            if not tool_calls:
                # 没有工具调用 = 模型给出了最终回复，本轮结束
                chat_service.add_message(db, conv.id, "assistant", content=text)
                yield _sse("done", {"conversation_id": conv.id})
                return

            # 有工具调用：持久化 assistant 消息（带 tool_calls），逐个执行并回填
            ordered = [tool_calls[i] for i in sorted(tool_calls)]
            call_dicts = [_tool_call_message(c) for c in ordered]
            chat_service.add_message(
                db,
                conv.id,
                "assistant",
                content=text,
                tool_calls_json=json.dumps(call_dicts, ensure_ascii=False),
            )
            messages.append(
                {"role": "assistant", "content": text or None, "tool_calls": call_dicts}
            )

            for call in ordered:
                wait_for_decision: list[int] = []
                yield _sse(
                    "tool_call",
                    {"status": "start", "tool": call["name"], "call_id": call["id"]},
                )
                result = tools.execute_tool(
                    db,
                    call["name"],
                    call["arguments"],
                    context={
                        "conversation_id": conv.id,
                        "source_message_id": user_message.id,
                    },
                )
                # 写入类提议：确认模式发 changes_proposed（等用户点接受）；
                # 自动模式立即接受（同一事务）并发 changes_applied，
                # 同时把 auto_applied 标记进结果——喂回模型后它会改口「已完成」
                if call["name"].startswith("propose_"):
                    try:
                        proposed = json.loads(result).get("change_ids") or []
                    except json.JSONDecodeError:
                        proposed = []
                    if proposed:
                        if auto_mode:
                            result, applied_ok = _auto_apply(db, proposed, result)
                            if applied_ok:
                                yield _sse(
                                    "changes_applied",
                                    {
                                        "change_ids": proposed,
                                        "count": len(proposed),
                                        "summary": _summarize(call["name"], result),
                                    },
                                )
                        else:
                            wait_for_decision = proposed
                # 澄清提问：把结构化问题推给前端（渲染成可点选的选项卡片）
                if call["name"] == "ask_user":
                    try:
                        ask = json.loads(result)
                    except json.JSONDecodeError:
                        ask = {}
                    if ask.get("asked"):
                        yield _sse(
                            "ask_user",
                            {
                                "question": ask.get("question", ""),
                                "options": ask.get("options") or [],
                                "call_id": call["id"],
                            },
                        )
                tool_message = chat_service.add_message(
                    db,
                    conv.id,
                    "tool",
                    content=result,
                    tool_call_id=call["id"],
                    tool_name=call["name"],
                )
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": result})
                if wait_for_decision:
                    yield _sse(
                        "changes_proposed",
                        {"change_ids": wait_for_decision, "count": len(wait_for_decision)},
                    )
                    yield _sse(
                        "tool_call",
                        {
                            "status": "end",
                            "tool": call["name"],
                            "call_id": call["id"],
                            "summary": "等待你接受或拒绝",
                        },
                    )
                    statuses = yield from _wait_for_change_resolution(db, wait_for_decision)
                    result = _record_user_resolution(result, statuses)
                    tool_message.content = result
                    db.commit()
                    messages[-1]["content"] = result
                    yield _sse(
                        "changes_resolved",
                        {
                            "change_ids": wait_for_decision,
                            "statuses": statuses,
                            "tool": call["name"],
                            "summary": _summarize(call["name"], result),
                        },
                    )
                else:
                    yield _sse(
                        "tool_call",
                        {
                            "status": "end",
                            "tool": call["name"],
                            "call_id": call["id"],
                            "summary": _summarize(call["name"], result),
                        },
                    )
            # 回到循环顶部：带着工具结果再次请求 LLM

        yield _sse("error", {"message": f"工具调用轮数超过上限（{MAX_TOOL_ROUNDS}），已终止本轮"})
    finally:
        db.close()
