"""阶段 8：统计复盘（数字必须与库一致）+ 动态重排（顺延学习块、保住 DDL）。"""
import json
from datetime import date, datetime, timedelta

from fastapi.testclient import TestClient

from app.agent.tools import execute_tool
from app.db.session import local_now
from app.models import Category, Event, Todo
from app.services.changes import _BLOCK_SUFFIX_RE, _resolve_reschedule_deadline
from app.services.statistics import compute_statistics

D = datetime


def _seed_stats(db_session):
    cat = Category(name="课程", color="#6366f1")
    db_session.add(cat)
    db_session.flush()
    db_session.add_all([
        Event(title="高数", start_at=D(2026, 12, 7, 8, 0), end_at=D(2026, 12, 7, 10, 0),
              category_id=cat.id),
        Event(title="写作业", start_at=D(2026, 12, 7, 14, 0), end_at=D(2026, 12, 7, 15, 30),
              source="agent", plan_task="数据结构作业"),
        Event(title="跑步", start_at=D(2026, 12, 8, 7, 0), end_at=D(2026, 12, 8, 8, 0)),
    ])
    db_session.add_all([
        Todo(title="已完成的事", status="done"),
        Todo(title="过期任务", status="pending", due_at=D(2020, 1, 1)),
        Todo(title="正常任务", status="pending"),
    ])
    db_session.commit()
    return cat


# ---- 统计 ----


def test_statistics_totals_and_categories(db_session):
    _seed_stats(db_session)
    stats = compute_statistics(db_session, D(2026, 12, 7, 0, 0), D(2026, 12, 8, 23, 59))
    # 120 + 90 + 60 = 270 分钟
    assert stats["total_busy_minutes"] == 270
    assert stats["event_count"] == 3
    cats = {c["category"]: c for c in stats["by_category"]}
    assert cats["课程"]["minutes"] == 120 and cats["课程"]["count"] == 1
    assert cats["未分类"]["minutes"] == 150
    assert stats["by_source_minutes"] == {"manual": 180, "agent": 90}


def test_statistics_keyword_filter(db_session):
    _seed_stats(db_session)
    stats = compute_statistics(
        db_session, D(2026, 12, 7, 0, 0), D(2026, 12, 8, 23, 59), keyword="作业"
    )
    assert stats["event_count"] == 1
    assert stats["total_busy_minutes"] == 90


def test_statistics_window_clipping(db_session):
    """跨窗口边界的日程只统计窗口内部分。"""
    _seed_stats(db_session)
    stats = compute_statistics(db_session, D(2026, 12, 7, 9, 0), D(2026, 12, 7, 23, 59))
    # 高数 9:00-10:00 只剩 60 分钟 + 写作业 90
    assert stats["total_busy_minutes"] == 150


def test_statistics_by_day_and_todos(db_session):
    _seed_stats(db_session)
    stats = compute_statistics(db_session, D(2026, 12, 7, 0, 0), D(2026, 12, 8, 23, 59))
    assert len(stats["by_day"]) == 2
    day1 = stats["by_day"][0]
    assert day1["date"] == "2026-12-07"
    assert day1["busy_minutes"] == 210 and day1["event_count"] == 2
    # 默认偏好 07:00-23:00 可排 = 960 分钟，减去已占 210
    assert day1["free_minutes"] == 960 - 210
    assert stats["todos"] == {"total": 3, "done": 1, "pending": 2, "overdue": 1}


def test_statistics_large_range_skips_by_day(db_session):
    stats = compute_statistics(db_session, D(2026, 1, 1), D(2026, 12, 31))
    assert stats["by_day"] == []


def test_statistics_tool(db_session):
    _seed_stats(db_session)
    out = json.loads(execute_tool(db_session, "get_statistics", json.dumps({
        "start": "2026-12-07T00:00:00", "end": "2026-12-08T23:59:59",
    })))
    assert out["total_busy_minutes"] == 270


# ---- 重排辅助 ----


def test_block_suffix_regex():
    assert _BLOCK_SUFFIX_RE.sub("", "复习高数 3/7") == "复习高数"
    assert _BLOCK_SUFFIX_RE.sub("", "复习高数") == "复习高数"  # 无后缀不变
    assert _BLOCK_SUFFIX_RE.sub("", "普通日程") == "普通日程"


def test_resolve_deadline_from_description():
    ev = Event(title="x", start_at=D(2026, 12, 7, 9, 0), end_at=D(2026, 12, 7, 10, 0),
               description="AI 学习计划 1/2 · 共 120 分钟 · 截止 12-20 23:00")
    got = _resolve_reschedule_deadline(None, [ev], date(2026, 12, 7))
    assert got == D(2026, 12, 20, 23, 0)


def test_resolve_deadline_explicit_wins():
    ev = Event(title="x", start_at=D(2026, 12, 7, 9, 0), end_at=D(2026, 12, 7, 10, 0),
               description="截止 12-20 23:00")
    got = _resolve_reschedule_deadline("2026-12-15T18:00:00", [ev], date(2026, 12, 7))
    assert got == D(2026, 12, 15, 18, 0)


# ---- 重排全流程 ----


def _make_study_blocks(db_session, task="复习高数", n=2):
    """在"今天"造 n 个已确认的 AI 学习块（模拟此前计划已接受）。"""
    today = local_now().replace(hour=6, minute=0, second=0, microsecond=0)
    deadline = local_now() + timedelta(days=3)
    ids = []
    for i in range(n):
        ev = Event(
            title=f"{task} {i + 1}/{n}",
            description=f"AI 学习计划 {i + 1}/{n} 总计 {60 * n} 分钟 截止 {deadline:%m-%d %H:%M}",
            start_at=today + timedelta(hours=i),
            end_at=today + timedelta(hours=i, minutes=50),
            source="agent",
            plan_task=task,
        )
        db_session.add(ev)
        ids.append(ev)
    db_session.commit()
    return ids, deadline


def test_reschedule_full_flow(client: TestClient, db_session):
    olds, deadline = _make_study_blocks(db_session)
    old_ids = [e.id for e in olds]

    out = json.loads(execute_tool(db_session, "propose_reschedule", json.dumps({
        "date": local_now().strftime("%Y-%m-%d"),
        "deadline": deadline.replace(hour=22, minute=0).isoformat(timespec="seconds"),
    })))
    assert out["feasible"] is True
    assert out["groups"][0]["old_blocks"] == 2
    n_new = out["groups"][0]["new_blocks"]
    # 变更 = 2 删 + n_new 建，全部 pending，日历未动
    assert out["proposed"] == 2 + n_new
    assert db_session.query(Event).count() == 2

    # 全部接受（显式传 ids —— 阶段 7 的教训）
    resp = client.post("/api/changes/accept-all", json={"ids": out["change_ids"]})
    assert resp.status_code == 200
    events = client.get("/api/events").json()
    assert all(e["id"] not in old_ids for e in events)          # 旧块已删
    assert all(e["plan_task"] == "复习高数" for e in events)     # 新块保留任务标记
    assert len(events) == n_new
    assert all(e["source"] == "agent" for e in events)
    # 新块都在未来（顺延）
    now_iso = local_now().isoformat(timespec="seconds")
    assert all(e["start_at"] >= now_iso[:13] for e in events)

    # 整组撤销：新块删除、旧块复活
    for cid in out["change_ids"]:
        assert client.post(f"/api/changes/{cid}/undo").status_code == 200
    restored = client.get("/api/events").json()
    assert len(restored) == 2
    assert {e["title"] for e in restored} == {"复习高数 1/2", "复习高数 2/2"}


def test_reschedule_ignores_manual_and_series_events(db_session):
    """手动日程和课表（source=agent 但无 plan_task）绝不被动。"""
    today = local_now().replace(hour=9, minute=0, second=0, microsecond=0)
    db_session.add_all([
        Event(title="手动会议", start_at=today, end_at=today + timedelta(hours=1)),
        Event(title="大学英语", start_at=today + timedelta(hours=2),
              end_at=today + timedelta(hours=3), source="agent", series_id=None),
    ])
    db_session.commit()
    out = json.loads(execute_tool(db_session, "propose_reschedule", json.dumps({
        "date": today.strftime("%Y-%m-%d"),
    })))
    assert out["feasible"] is False
    assert "没有可重排" in out["errors"][0]["error"]


def test_reschedule_infeasible_no_changes(db_session):
    _make_study_blocks(db_session, n=2)
    tight = (local_now() + timedelta(minutes=20)).isoformat(timespec="seconds")
    out = json.loads(execute_tool(db_session, "propose_reschedule", json.dumps({
        "date": local_now().strftime("%Y-%m-%d"), "deadline": tight,
    })))
    assert out["feasible"] is False
    assert out["proposed"] == 0 and out["change_ids"] == []
    assert "note" in out  # 引导模型如实告知缺口
