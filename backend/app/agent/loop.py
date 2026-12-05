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
from collections.abc import Iterator

from openai import OpenAIError

from app.agent import llm, prompts, tools
from app.db.session import SessionLocal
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
    if tool_name == "query_events":
        return f"查到 {data.get('count', 0)} 条日程"
    if tool_name == "query_todos":
        return f"查到 {data.get('count', 0)} 条待办"
    return "执行完成"


def agent_stream(conversation_id: int | None, user_text: str) -> Iterator[str]:
    """执行一轮 Agent 对话，流式产出 SSE 事件。

    事件类型（前端 CopilotPanel 消费）：
    - conversation:   {conversation_id}          会话已就绪（新建时前端保存 id）
    - message_delta:  {text}                     助手回复文本增量（逐字渲染）
    - tool_call:      {status, tool, call_id, summary?}  工具调用开始/结束
    - error:          {message}                  可展示给用户的错误
    - done:           {conversation_id}          本轮正常结束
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
        chat_service.add_message(db, conv.id, "user", content=user_text)

        # 2) 组装上下文：系统提示词 + 完整历史转录（LLM 的"记忆"=重发历史）
        messages: list[dict] = [{"role": "system", "content": prompts.build_system_prompt()}]
        messages += chat_service.to_llm_messages(chat_service.list_messages(db, conv.id))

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
                yield _sse(
                    "tool_call",
                    {"status": "start", "tool": call["name"], "call_id": call["id"]},
                )
                result = tools.execute_tool(db, call["name"], call["arguments"])
                yield _sse(
                    "tool_call",
                    {
                        "status": "end",
                        "tool": call["name"],
                        "call_id": call["id"],
                        "summary": _summarize(call["name"], result),
                    },
                )
                chat_service.add_message(
                    db,
                    conv.id,
                    "tool",
                    content=result,
                    tool_call_id=call["id"],
                    tool_name=call["name"],
                )
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": result})
            # 回到循环顶部：带着工具结果再次请求 LLM

        yield _sse("error", {"message": f"工具调用轮数超过上限（{MAX_TOOL_ROUNDS}），已终止本轮"})
    finally:
        db.close()
