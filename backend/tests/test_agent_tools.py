"""工具层测试：execute_tool 的分发、结果结构、错误兜底（永不抛异常）。"""
import json
from datetime import datetime

from app.agent.tools import TOOLS_SCHEMA, execute_tool
from app.models import Event, Todo


def _seed(db_session):
    db_session.add(
        Event(
            title="数据结构",
            location="教二205",
            start_at=datetime(2026, 12, 8, 10, 0),
            end_at=datetime(2026, 12, 8, 11, 40),
        )
    )
    db_session.add(Todo(title="取快递", status="pending", estimate_minutes=20))
    db_session.add(Todo(title="已读完的论文", status="done"))
    db_session.commit()


def test_schema_and_registry_consistent():
    """Schema 里声明的工具必须都有实现（防止定义/注册表不同步）。"""
    from app.agent.tools import _REGISTRY

    schema_names = {t["function"]["name"] for t in TOOLS_SCHEMA}
    assert schema_names == set(_REGISTRY)


def test_query_events(db_session):
    _seed(db_session)
    out = json.loads(
        execute_tool(
            db_session,
            "query_events",
            '{"start": "2026-12-08T00:00:00", "end": "2026-12-08T23:59:59"}',
        )
    )
    assert out["count"] == 1
    assert out["events"][0]["title"] == "数据结构"
    assert out["events"][0]["start"] == "2026-12-08 10:00"
    assert out["events"][0]["location"] == "教二205"


def test_query_events_empty_range(db_session):
    _seed(db_session)
    out = json.loads(
        execute_tool(
            db_session,
            "query_events",
            '{"start": "2026-12-09T00:00:00", "end": "2026-12-09T23:59:59"}',
        )
    )
    assert out == {"count": 0, "events": []}


def test_query_todos_status_filter(db_session):
    _seed(db_session)
    pending = json.loads(execute_tool(db_session, "query_todos", '{"status": "pending"}'))
    assert pending["count"] == 1
    assert pending["todos"][0]["title"] == "取快递"

    done = json.loads(execute_tool(db_session, "query_todos", '{"status": "done"}'))
    assert done["count"] == 1

    # 缺省 status 默认查未完成
    default = json.loads(execute_tool(db_session, "query_todos", "{}"))
    assert default["count"] == 1

    everything = json.loads(execute_tool(db_session, "query_todos", '{"status": "all"}'))
    assert everything["count"] == 2


def test_check_time_conflicts(db_session):
    _seed(db_session)  # 本文件的 _seed：数据结构 12-08 10:00-11:40
    out = json.loads(execute_tool(
        db_session, "check_time_conflicts",
        '{"start": "2026-12-08T11:00:00", "end": "2026-12-08T12:00:00"}',
    ))
    assert out["has_conflict"] is True
    assert out["conflicts"][0]["title"] == "数据结构"
    assert len(out["suggestions"]) >= 1
    # 建议时段本身必须无冲突（建议是可执行的，不是糊弄模型的）
    for s in out["suggestions"]:
        free = json.loads(execute_tool(db_session, "check_time_conflicts", json.dumps({
            "start": s["start"].replace(" ", "T") + ":00",
            "end": s["end"].replace(" ", "T") + ":00",
        })))
        assert free["has_conflict"] is False


def test_check_time_conflicts_free_slot(db_session):
    _seed(db_session)
    out = json.loads(execute_tool(
        db_session, "check_time_conflicts",
        '{"start": "2026-12-08T14:00:00", "end": "2026-12-08T15:00:00"}',
    ))
    assert out == {"has_conflict": False, "conflicts": [], "suggestions": []}


def test_ask_user_tool(db_session):
    out = json.loads(execute_tool(
        db_session, "ask_user",
        json.dumps({"question": "会议安排在几点？", "options": ["上午10点", "下午2点"]},
                   ensure_ascii=False),
    ))
    assert out["asked"] is True
    assert out["question"] == "会议安排在几点？"
    assert out["options"] == ["上午10点", "下午2点"]


def test_ask_user_validates(db_session):
    assert "error" in json.loads(execute_tool(db_session, "ask_user", "{}"))
    bad = json.loads(execute_tool(
        db_session, "ask_user", json.dumps({"question": "x", "options": "不是数组"})
    ))
    assert "error" in bad


def test_bad_arguments_returns_error_not_raise(db_session):
    """坏参数/坏 JSON/未知工具都返回错误 JSON，绝不抛异常（错误喂回模型自纠错）。"""
    bad_time = json.loads(
        execute_tool(db_session, "query_events", '{"start": "不是时间", "end": "x"}')
    )
    assert "error" in bad_time

    broken = json.loads(execute_tool(db_session, "query_events", "{broken json"))
    assert "error" in broken

    unknown = json.loads(execute_tool(db_session, "launch_missiles", "{}"))
    assert "error" in unknown

    missing = json.loads(execute_tool(db_session, "query_events", "{}"))
    assert "error" in missing  # 缺 start/end -> KeyError 被兜底转错误信息
