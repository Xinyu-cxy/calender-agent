"""待确认变更全链路测试：提议 -> 预览 -> 接受/拒绝 -> 撤销 -> 批量事务。

覆盖 Human-in-the-loop 的核心承诺：
- 提议阶段绝不碰真实日历（Event/Todo 表零写入）；
- 接受才落库，且带 source=agent 标记；
- update/delete 接受前有 entity_snapshot 供 Diff，接受后可 undo 恢复；
- accept_all 是同一事务：一条失败整批回滚。
"""
import json
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

import app.agent.loop as loop_module
from app.agent.tools import execute_tool
from app.models import Event, PendingChange
from tests.test_chat_stream import FakeClient, _chunk, _frag


def _seed_event(db_session, title="项目评审") -> Event:
    ev = Event(
        title=title,
        start_at=datetime(2026, 12, 8, 16, 0),
        end_at=datetime(2026, 12, 8, 17, 0),
    )
    db_session.add(ev)
    db_session.commit()
    db_session.refresh(ev)
    return ev


def _propose_events(db_session, changes, conversation_id=None) -> dict:
    return json.loads(
        execute_tool(
            db_session,
            "propose_event_changes",
            json.dumps({"changes": changes}, ensure_ascii=False),
            context={"conversation_id": conversation_id},
        )
    )


CREATE_MEETING = {
    "operation": "create",
    "title": "会议",
    "start_at": "2026-12-09T16:00:00",
    "end_at": "2026-12-09T17:00:00",
}


# ---- 提议层：只生成预览，不碰真实数据 ----


def test_propose_create_does_not_touch_events(db_session):
    out = _propose_events(db_session, [CREATE_MEETING])
    assert out["proposed"] == 1
    assert out["errors"] == []
    assert db_session.query(Event).count() == 0  # 关键：日历零写入
    change = db_session.get(PendingChange, out["change_ids"][0])
    assert change.status == "pending"
    assert json.loads(change.payload)["title"] == "会议"


def test_propose_reports_per_item_errors(db_session):
    out = _propose_events(db_session, [
        CREATE_MEETING,
        {"operation": "update", "event_id": 999, "title": "目标不存在"},
        {"operation": "create", "start_at": "2026-12-09T16:00:00", "end_at": "2026-12-09T15:00:00"},
    ])
    assert out["proposed"] == 1  # 好的一条不受坏条目影响
    assert len(out["errors"]) == 2


def test_propose_update_merged_time_validation(db_session):
    ev = _seed_event(db_session)  # 16:00-17:00
    out = _propose_events(db_session, [
        {"operation": "update", "event_id": ev.id, "end_at": "2026-12-08T15:00:00"},
    ])
    assert out["proposed"] == 0
    assert "结束时间" in out["errors"][0]["error"]


# ---- REST：接受 / 拒绝 / 撤销 ----


def test_accept_create_writes_event_with_agent_source(client: TestClient, db_session):
    cid = _propose_events(db_session, [CREATE_MEETING])["change_ids"][0]
    resp = client.post(f"/api/changes/{cid}/accept")
    assert resp.status_code == 200
    assert resp.json()["status"] == "accepted"
    events = client.get("/api/events").json()
    assert len(events) == 1
    assert events[0]["title"] == "会议"
    assert events[0]["source"] == "agent"  # 来源标记，前端可区分 AI 写入


def test_reject_keeps_calendar_untouched(client: TestClient, db_session):
    cid = _propose_events(db_session, [CREATE_MEETING])["change_ids"][0]
    assert client.post(f"/api/changes/{cid}/reject").json()["status"] == "rejected"
    assert client.get("/api/events").json() == []
    # 已拒绝的不能再接受/拒绝（状态机保护）
    assert client.post(f"/api/changes/{cid}/reject").status_code == 400
    assert client.post(f"/api/changes/{cid}/accept").status_code == 400


def test_update_flow_snapshot_accept_undo(client: TestClient, db_session):
    ev = _seed_event(db_session)
    cid = _propose_events(db_session, [
        {"operation": "update", "event_id": ev.id,
         "start_at": "2026-12-08T16:30:00", "end_at": "2026-12-08T17:30:00"},
    ])["change_ids"][0]

    # 预览阶段：列表接口带目标当前状态（前端 Diff 的数据源）
    listing = client.get("/api/changes", params={"status": "pending"}).json()
    assert listing[0]["entity_snapshot"]["start_at"].startswith("2026-12-08T16:00")
    assert listing[0]["payload"]["start_at"].startswith("2026-12-08T16:30")

    client.post(f"/api/changes/{cid}/accept")
    after = client.get(f"/api/events/{ev.id}").json()
    assert after["start_at"].startswith("2026-12-08T16:30")

    resp = client.post(f"/api/changes/{cid}/undo")
    assert resp.json()["status"] == "undone"
    restored = client.get(f"/api/events/{ev.id}").json()
    assert restored["start_at"].startswith("2026-12-08T16:00")
    assert restored["end_at"].startswith("2026-12-08T17:00")


def test_delete_accept_then_undo_recreates(client: TestClient, db_session):
    ev = _seed_event(db_session, title="旧会议")
    cid = _propose_events(db_session, [{"operation": "delete", "event_id": ev.id}])["change_ids"][0]

    client.post(f"/api/changes/{cid}/accept")
    assert client.get(f"/api/events/{ev.id}").status_code == 404

    client.post(f"/api/changes/{cid}/undo")
    events = client.get("/api/events").json()
    assert len(events) == 1
    assert events[0]["title"] == "旧会议"
    # 注：不断言 id 变化——SQLite 的 rowid 会复用（删掉最大 id 后新行沿用同号）


def test_undo_create_removes_event(client: TestClient, db_session):
    cid = _propose_events(db_session, [CREATE_MEETING])["change_ids"][0]
    client.post(f"/api/changes/{cid}/accept")
    assert len(client.get("/api/events").json()) == 1
    client.post(f"/api/changes/{cid}/undo")
    assert client.get("/api/events").json() == []


def test_propose_reports_conflicts(db_session):
    """提议与现有日程重叠时：预览照常生成（允许重叠），但结果必须带冲突信息。"""
    _seed_event(db_session)  # 项目评审 16:00-17:00
    out = _propose_events(db_session, [
        {"operation": "create", "title": "重叠会议",
         "start_at": "2026-12-08T16:30:00", "end_at": "2026-12-08T17:30:00"},
    ])
    assert out["proposed"] == 1
    assert len(out["conflicts"]) == 1
    assert out["conflicts"][0]["conflicts"][0]["title"] == "项目评审"
    assert "conflict_hint" in out


def test_accept_all_batch(client: TestClient, db_session):
    _propose_events(db_session, [
        {"operation": "create", "title": "A", "start_at": "2026-12-09T09:00:00",
         "end_at": "2026-12-09T10:00:00"},
        {"operation": "create", "title": "B", "start_at": "2026-12-09T10:00:00",
         "end_at": "2026-12-09T11:00:00"},
    ])
    resp = client.post("/api/changes/accept-all", json={})
    assert resp.status_code == 200
    assert len(resp.json()) == 2
    assert len(client.get("/api/events").json()) == 2


def test_accept_all_atomic_rollback(client: TestClient, db_session):
    """批量接受是同一事务：混入一条坏变更（目标已不存在）-> 整批回滚。"""
    _seed_event(db_session, title="会被更新")
    _propose_events(db_session, [
        {"operation": "create", "title": "新的一条", "start_at": "2026-12-09T09:00:00",
         "end_at": "2026-12-09T10:00:00"},
    ])
    bad = PendingChange(
        entity_type="event", operation="update", entity_id=999,
        payload=json.dumps({"title": "X"}), status="pending",
    )
    db_session.add(bad)
    db_session.commit()

    resp = client.post("/api/changes/accept-all", json={})
    assert resp.status_code == 400

    titles = [e["title"] for e in client.get("/api/events").json()]
    assert "新的一条" not in titles  # 好的那条也被回滚了
    pending = client.get("/api/changes", params={"status": "pending"}).json()
    assert len(pending) == 2  # 两条都还停在 pending


# ---- Todo 变更 ----


def test_todo_propose_accept_undo(client: TestClient, db_session):
    out = json.loads(execute_tool(
        db_session,
        "propose_todo_changes",
        json.dumps({"changes": [
            {"operation": "create", "title": "买牛奶", "estimate_minutes": 15},
        ]}, ensure_ascii=False),
        context={"conversation_id": None},
    ))
    cid = out["change_ids"][0]
    client.post(f"/api/changes/{cid}/accept")
    todos = client.get("/api/todos").json()
    assert len(todos) == 1
    assert todos[0]["title"] == "买牛奶"
    assert todos[0]["source"] == "agent"
    client.post(f"/api/changes/{cid}/undo")
    assert client.get("/api/todos").json() == []


# ---- SSE 集成：Agent 对话中产生提议 ----


@pytest.mark.parametrize(
    ("decision", "expected_status", "expected_event_count"),
    [("accept", "accepted", 1), ("reject", "rejected", 0)],
)
def test_sse_waits_for_change_decision_before_final_reply(
    client: TestClient, db_session, monkeypatch, decision, expected_status, expected_event_count
):
    """确认模式在接受/拒绝前不请求最终回复，处理决定后恢复本轮对话。"""
    args_json = json.dumps({"changes": [CREATE_MEETING]}, ensure_ascii=False)
    round1 = [
        _chunk(tool_calls=[_frag(0, frag_id="call_p1",
                                 name="propose_event_changes", arguments=None)]),
        _chunk(tool_calls=[_frag(0, arguments=args_json[:20])]),
        _chunk(tool_calls=[_frag(0, arguments=args_json[20:])]),
    ]
    round2 = [_chunk(content="已生成预览，请在日历上确认。")]
    fake = FakeClient([round1, round2])
    monkeypatch.setattr(loop_module.llm, "get_llm_client", lambda: fake)

    stream = loop_module.agent_stream(None, "明天下午4点加个会")
    chunks = []
    for chunk in stream:
        chunks.append(chunk)
        if "event: changes_proposed" in chunk:
            break
    proposal = next(chunk for chunk in chunks if "event: changes_proposed" in chunk)
    change_id = json.loads(proposal.split("data: ", 1)[1])["change_ids"][0]

    assert fake.chat.completions.calls == 1
    assert not any("event: message_delta" in chunk for chunk in chunks)
    assert db_session.query(PendingChange).count() == 1
    assert db_session.query(Event).count() == 0

    response = client.post(f"/api/changes/{change_id}/{decision}")
    assert response.status_code == 200
    chunks.extend(stream)
    body = "".join(chunks)
    stream.close()

    assert "event: changes_resolved" in body
    assert "event: done" in body
    assert fake.chat.completions.calls == 2
    assert db_session.query(Event).count() == expected_event_count
    second = fake.chat.completions.received[1]
    tool_msg = next(message for message in second["messages"] if message["role"] == "tool")
    assert json.loads(tool_msg["content"])["user_resolution"]["decision"] == expected_status

    conversation_id = client.get("/api/conversations").json()[0]["id"]
    user_message = next(
        message
        for message in client.get(f"/api/conversations/{conversation_id}/messages").json()
        if message["role"] == "user"
    )
    change = client.get("/api/changes").json()[0]
    assert change["source_message_id"] == user_message["id"]

    new_conversation = "".join(loop_module.agent_stream(None, "开启新对话"))
    assert "event: done" in new_conversation


# ---- 自动模式：无需手动确认，系统立即接受（保留撤销通道）----


def test_auto_mode_applies_without_confirmation(client: TestClient, db_session, monkeypatch):
    args_json = json.dumps({"changes": [CREATE_MEETING]}, ensure_ascii=False)
    round1 = [
        _chunk(tool_calls=[
            _frag(0, frag_id="c1", name="propose_event_changes", arguments=args_json)
        ]),
    ]
    round2 = [_chunk(content="已为你添加会议，如需反悔可撤销。")]
    fake = FakeClient([round1, round2])
    monkeypatch.setattr(loop_module.llm, "get_llm_client", lambda: fake)

    with client.stream(
        "POST", "/api/chat", json={"message": "明天下午4点加个会", "auto_mode": True}
    ) as resp:
        body = "".join(resp.iter_text())

    # SSE：自动模式发 changes_applied，不发 changes_proposed
    assert "event: changes_applied" in body
    assert "event: changes_proposed" not in body

    # 日程已直接落库（source=agent）；变更记录状态 accepted（撤销通道保留）
    events = client.get("/api/events").json()
    assert len(events) == 1
    assert events[0]["source"] == "agent"
    changes = client.get("/api/changes").json()
    assert changes[0]["status"] == "accepted"

    # 喂回模型的工具结果带 auto_applied 标记（模型据此改口"已完成"而非"请确认"）
    second = fake.chat.completions.received[1]
    tool_msg = next(m for m in second["messages"] if m["role"] == "tool")
    assert json.loads(tool_msg["content"])["auto_applied"] is True

    # 自动应用的变更依然可撤销
    client.post(f"/api/changes/{changes[0]['id']}/undo")
    assert client.get("/api/events").json() == []


def test_system_prompt_reflects_mode():
    """两种模式的提示词各自声明工作模式（模型措辞的依据）。"""
    from app.agent.prompts import build_system_prompt

    assert "自动模式" in build_system_prompt(auto_mode=True)
    assert "确认模式" in build_system_prompt(auto_mode=False)


# ---- Agent 分类权限（用户授权）：提议 -> 确认 -> 撤销 ----


def test_category_propose_accept_undo(client: TestClient, db_session):
    out = json.loads(execute_tool(
        db_session, "propose_category_changes",
        json.dumps({"changes": [{"operation": "create", "name": "会议", "color": "#8b5cf6"}]},
                   ensure_ascii=False),
    ))
    assert out["proposed"] == 1
    cid = out["change_ids"][0]
    assert client.post(f"/api/changes/{cid}/accept").status_code == 200
    cats = client.get("/api/categories").json()
    assert any(c["name"] == "会议" and c["color"] == "#8b5cf6" for c in cats)
    new_id = next(c["id"] for c in cats if c["name"] == "会议")
    assert client.post(f"/api/changes/{cid}/undo").status_code == 200
    assert all(c["id"] != new_id for c in client.get("/api/categories").json())


def test_category_duplicate_rejected_at_propose(client: TestClient, db_session):
    client.post("/api/categories", json={"name": "课程", "color": "#6366f1"})
    out = json.loads(execute_tool(
        db_session, "propose_category_changes",
        json.dumps({"changes": [{"operation": "create", "name": "课程"}]}, ensure_ascii=False),
    ))
    assert out["proposed"] == 0
    assert "已存在" in out["errors"][0]["error"]


def test_query_categories_tool(client: TestClient, db_session):
    client.post("/api/categories", json={"name": "学习", "color": "#10b981"})
    out = json.loads(execute_tool(db_session, "query_categories", "{}"))
    assert out["count"] == 1
    assert out["categories"][0]["name"] == "学习"


# ---- 回归：真实事故「LLM 输出 category_id=0 导致 accept 炸外键」（2026-12-05）----


def test_propose_normalizes_category_id_zero(client: TestClient, db_session):
    """Qwen 会把「无分类」写成 category_id=0：必须归一化为 null 而不是落库炸 FK。"""
    out = _propose_events(db_session, [{
        "operation": "create", "title": "看电影",
        "start_at": "2027-01-05T18:00:00", "end_at": "2027-01-05T21:00:00",
        "category_id": 0,
    }])
    assert out["proposed"] == 1 and out["errors"] == []
    cid = out["change_ids"][0]
    assert client.post(f"/api/changes/{cid}/accept").status_code == 200
    events = client.get("/api/events").json()
    assert len(events) == 1
    assert events[0]["category_id"] is None  # 0 已被归一化为无分类


def test_propose_rejects_nonexistent_category(db_session):
    out = _propose_events(db_session, [{
        "operation": "create", "title": "X",
        "start_at": "2027-01-05T18:00:00", "end_at": "2027-01-05T21:00:00",
        "category_id": 999,
    }])
    assert out["proposed"] == 0
    assert "分类" in out["errors"][0]["error"]


def test_accept_after_category_deleted_400_not_500(client: TestClient, db_session, category_id):
    """提议后分类被用户删除：accept 应 400 明确报错，而非 500 IntegrityError。"""
    out = _propose_events(db_session, [{
        "operation": "create", "title": "带分类",
        "start_at": "2027-01-05T18:00:00", "end_at": "2027-01-05T21:00:00",
        "category_id": category_id,
    }])
    cid = out["change_ids"][0]
    assert client.delete(f"/api/categories/{category_id}").status_code == 204
    resp = client.post(f"/api/changes/{cid}/accept")
    assert resp.status_code == 400
    assert "分类" in resp.json()["detail"]


def test_manual_api_rejects_category_id_zero(client: TestClient):
    """手动 API 对 0 是严格拒绝（422）：归一化宽容只给 LLM 工具层。"""
    resp = client.post("/api/events", json={
        "title": "X", "start_at": "2027-01-05T18:00:00",
        "end_at": "2027-01-05T21:00:00", "category_id": 0,
    })
    assert resp.status_code == 422


def test_auto_apply_error_message_never_empty(db_session, monkeypatch):
    """SQLAlchemy IntegrityError 的 .detail 是 list（空时 []），
    曾把错误渲染成「自动应用失败：[]」。修复后必须回退为「类型: 消息」。"""

    class WeirdError(Exception):
        detail: list = []  # 模拟 SQLAlchemy StatementError.detail

    def _boom(_db, ids=None):
        raise WeirdError("FOREIGN KEY constraint failed")

    monkeypatch.setattr(loop_module.changes_service, "accept_all", _boom)
    out, ok = loop_module._auto_apply(db_session, [1], '{"proposed": 1, "change_ids": [1]}')
    assert ok is False
    err = json.loads(out)["auto_apply_error"]
    assert "WeirdError" in err
    assert "FOREIGN KEY" in err
    assert err != "自动应用失败：[]"


def test_series_auto_apply_summary_uses_instance_count():
    summary = loop_module._summarize(
        "propose_series_events",
        json.dumps({
            "instance_count": 169,
            "category_name": "课程",
            "auto_applied": True,
        }, ensure_ascii=False),
    )
    assert summary == "课表已自动导入 169 节课，分类：课程（可撤销）"
