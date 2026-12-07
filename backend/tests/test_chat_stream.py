"""Agent 循环端到端测试：用假 LLM 客户端驱动完整的「工具调用 → 回填 → 最终回复」流程。

为什么用假客户端（monkeypatch）而不是真实调用 Qwen：
- 测试必须确定性、可重复、零成本、离线可跑；
- 假客户端按剧本返回流式 chunk，可以精确断言 SSE 事件序列与落库转录；
- 真实 LLM 联调放在开发环境手动验收（填好 .env 后在 UI 里对话）。
"""
import json
from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import app.agent.loop as loop_module
from app.agent.llm import LLMNotConfiguredError
from app.models import Event

# ---- 假 LLM：按剧本产出流式 chunk ----


def _chunk(content=None, tool_calls=None):
    delta = SimpleNamespace(content=content, tool_calls=tool_calls)
    return SimpleNamespace(choices=[SimpleNamespace(delta=delta, finish_reason=None)])


def _frag(index=0, frag_id=None, name=None, arguments=None):
    """模拟流式 tool_call 碎片：id/name 在首片，arguments 分多片到达。"""
    return SimpleNamespace(
        index=index, id=frag_id, function=SimpleNamespace(name=name, arguments=arguments)
    )


class FakeCompletions:
    def __init__(self, scripts):
        self.scripts = scripts
        self.calls = 0
        self.received = []  # 记录每轮收到的请求参数（messages/tools），供断言

    def create(self, **kwargs):
        self.received.append(kwargs)
        script = self.scripts[min(self.calls, len(self.scripts) - 1)]
        self.calls += 1
        return iter(script)


class FakeClient:
    def __init__(self, scripts):
        completions = FakeCompletions(scripts)
        self.chat = SimpleNamespace(completions=completions)


# 剧本：第 1 轮模型发起 query_events 工具调用（碎片化到达），第 2 轮给出最终文本
TOOL_ROUND = [
    _chunk(tool_calls=[_frag(0, frag_id="call_abc", name="query_events", arguments=None)]),
    _chunk(tool_calls=[_frag(0, arguments='{"start": "2026-12-08T00:00:00", ')]),
    _chunk(tool_calls=[_frag(0, arguments='"end": "2026-12-08T23:59:59"}')]),
]
FINAL_ROUND = [
    _chunk(content="你那天"),
    _chunk(content="有 1 节课：数据结构。"),
    _chunk(),  # 空的收尾帧
]


@pytest.fixture()
def fake_llm(monkeypatch):
    client = FakeClient([TOOL_ROUND, FINAL_ROUND])
    monkeypatch.setattr(loop_module.llm, "get_llm_client", lambda: client)
    return client


# ---- SSE 解析辅助（与前端 sse.ts 同样的约定：event 行 + data 行 + 空行分隔）----


def parse_sse(body: str) -> list[dict]:
    events = []
    for block in body.split("\n\n"):
        block = block.strip()
        if not block:
            continue
        item = {"event": "message", "data": None}
        for line in block.splitlines():
            if line.startswith("event: "):
                item["event"] = line[len("event: ") :]
            elif line.startswith("data: "):
                item["data"] = json.loads(line[len("data: ") :])
        events.append(item)
    return events


def _post_chat(client: TestClient, message: str, conversation_id: int | None = None) -> list[dict]:
    with client.stream(
        "POST", "/api/chat", json={"conversation_id": conversation_id, "message": message}
    ) as resp:
        assert resp.status_code == 200
        body = "".join(resp.iter_text())
    return parse_sse(body)


def test_agent_tool_roundtrip(client: TestClient, fake_llm, db_session):
    """完整走一遍：用户提问 → 工具调用 → 结果回填 → 流式最终回复 → 转录落库。"""
    db_session.add(
        Event(
            title="数据结构",
            start_at=datetime(2026, 12, 8, 10, 0),
            end_at=datetime(2026, 12, 8, 11, 40),
        )
    )
    db_session.commit()

    events = _post_chat(client, "12月8日有什么安排？")
    names = [e["event"] for e in events]

    # 事件序列：conversation → tool_call(start/end) → message_delta×N → done
    assert names[0] == "conversation"
    assert names.count("tool_call") == 2
    tool_events = [e["data"] for e in events if e["event"] == "tool_call"]
    assert tool_events[0]["status"] == "start"
    assert tool_events[0]["tool"] == "query_events"
    assert tool_events[1]["status"] == "end"
    assert tool_events[1]["summary"] == "查到 1 条日程"
    assert names[-1] == "done"

    # 流式文本增量拼接后 = 完整回复
    text = "".join(e["data"]["text"] for e in events if e["event"] == "message_delta")
    assert text == "你那天有 1 节课：数据结构。"

    # 第 2 轮 LLM 收到的上下文：system + user + assistant(tool_calls) + tool（历史回填正确）
    assert fake_llm.chat.completions.calls == 2
    second = fake_llm.chat.completions.received[1]
    roles = [m["role"] for m in second["messages"]]
    assert roles == ["system", "user", "assistant", "tool"]
    assert second["messages"][2]["tool_calls"][0]["function"]["name"] == "query_events"
    tool_result = json.loads(second["messages"][3]["content"])
    assert tool_result["count"] == 1
    assert tool_result["events"][0]["title"] == "数据结构"

    # 转录完整落库：user / assistant(tool_calls) / tool / assistant(final)
    conv_id = events[0]["data"]["conversation_id"]
    msgs = client.get(f"/api/conversations/{conv_id}/messages").json()
    assert [m["role"] for m in msgs] == ["user", "assistant", "tool", "assistant"]
    assert json.loads(msgs[1]["tool_calls_json"])[0]["function"]["name"] == "query_events"
    assert msgs[3]["content"] == "你那天有 1 节课：数据结构。"

    # 会话列表可见，标题取首条消息
    convs = client.get("/api/conversations").json()
    assert any(c["id"] == conv_id and "12月8日" in c["title"] for c in convs)


def test_second_turn_replays_history(client: TestClient, fake_llm, db_session):
    """第二轮对话带上 conversation_id：历史（含上一轮工具转录）被重发。"""
    first = _post_chat(client, "12月8日有什么安排？")
    conv_id = first[0]["data"]["conversation_id"]

    _post_chat(client, "哦知道了", conversation_id=conv_id)

    # 共 3 次 LLM 调用（第一轮 2 次 + 第二轮 1 次）
    assert fake_llm.chat.completions.calls == 3
    third = fake_llm.chat.completions.received[2]
    roles = [m["role"] for m in third["messages"]]
    # system + 完整历史(user, assistant+tool_calls, tool, assistant) + 本轮 user
    assert roles == ["system", "user", "assistant", "tool", "assistant", "user"]
    assert third["messages"][-1]["content"] == "哦知道了"


def test_missing_api_key_yields_friendly_error(client: TestClient, monkeypatch):
    """未配置 API Key：返回可操作的 error 事件，而不是 500。"""

    def _raise():
        raise LLMNotConfiguredError("LLM API Key 未配置：请在阿里云百炼控制台创建")

    monkeypatch.setattr(loop_module.llm, "get_llm_client", _raise)
    events = _post_chat(client, "你好")
    assert events[-1]["event"] == "error"
    assert "百炼" in events[-1]["data"]["message"]


def test_llm_api_error_yields_error_event(client: TestClient, monkeypatch):
    """LLM 服务异常（网络/限流/鉴权）：转成 error 事件，对话不崩溃。"""
    import httpx
    from openai import APIConnectionError

    # APIConnectionError 构造需要真实的 httpx.Request（内部会读 request.headers）
    fake_request = httpx.Request("POST", "https://dashscope.aliyuncs.com/compatible-mode/v1")

    class BrokenClient:
        chat = SimpleNamespace(
            completions=SimpleNamespace(
                create=lambda **kw: (_ for _ in ()).throw(
                    APIConnectionError(request=fake_request)
                )
            )
        )

    monkeypatch.setattr(loop_module.llm, "get_llm_client", lambda: BrokenClient())
    events = _post_chat(client, "你好")
    assert events[-1]["event"] == "error"
    assert "LLM 服务调用失败" in events[-1]["data"]["message"]


def test_sse_emits_ask_user(client: TestClient, db_session, monkeypatch):
    """模型调用 ask_user：SSE 推送结构化问题（前端渲染成选项卡片）。"""
    args_json = json.dumps(
        {"question": "会议安排在几点？", "options": ["上午10点", "下午2点"]}, ensure_ascii=False
    )
    round1 = [_chunk(tool_calls=[_frag(0, frag_id="c1", name="ask_user", arguments=args_json)])]
    round2 = [_chunk(content="好的，等你的选择。")]
    fake = FakeClient([round1, round2])
    monkeypatch.setattr(loop_module.llm, "get_llm_client", lambda: fake)

    with client.stream("POST", "/api/chat", json={"message": "帮我安排个会"}) as resp:
        body = "".join(resp.iter_text())

    assert "event: ask_user" in body
    assert "会议安排在几点？" in body
    assert "上午10点" in body


def test_messages_404_for_missing_conversation(client: TestClient):
    assert client.get("/api/conversations/999/messages").status_code == 404
