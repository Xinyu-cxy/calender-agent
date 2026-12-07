"""阶段 7：学习规划算法、偏好、PDF 解析、学习计划提议全链路。

排期是确定性算法：给定同样的日历与偏好，结果必须可复现、可单测——
这是「算法算、模型说」原则里"算"的那一半。
"""
import json
from datetime import datetime, timedelta

from fastapi.testclient import TestClient

from app.agent.tools import execute_tool
from app.db.session import local_now
from app.models import Event
from app.services import planning
from app.services import preferences as preferences_service
from app.services.documents import count_questions, extract_pdf_facts
from app.services.series import expand_patterns  # noqa: F401  (保持导入一致性检查)

D = datetime


def _set_prefs(db_session, **kw):
    p = preferences_service.get_preferences(db_session)
    for k, v in kw.items():
        setattr(p, k, v)
    db_session.commit()
    return p


# ---- 排期算法（纯逻辑 + 内存库）----


def test_plan_respects_sleep_events_and_total(db_session):
    _set_prefs(db_session, sleep_start="23:00", sleep_end="07:00",
               daily_max_minutes=240, block_min_minutes=45, block_max_minutes=120)
    db_session.add(Event(title="上课", start_at=D(2026, 12, 8, 8, 0), end_at=D(2026, 12, 8, 12, 0)))
    db_session.commit()

    plan = planning.compute_study_plan(
        db_session, total_minutes=120, deadline=D(2026, 12, 8, 22, 59),
        start_from=D(2026, 12, 8, 7, 0),
    )
    assert plan["feasible"] is True
    total = sum(
        (D.fromisoformat(b["end_at"]) - D.fromisoformat(b["start_at"])).seconds // 60
        for b in plan["blocks"]
    )
    assert total == 120
    for b in plan["blocks"]:
        assert b["start_at"] >= "2026-12-08T07:00:00"  # 不早于起床
        assert b["end_at"] <= "2026-12-08T23:00:00"    # 不晚于就寝
        # 不与 8:00-12:00 的课重叠（7-8 点课前空档是合法排期位）
        overlaps_class = (
            b["start_at"] < "2026-12-08T12:00:00" and b["end_at"] > "2026-12-08T08:00:00"
        )
        assert not overlaps_class


def test_plan_skips_busy_windows(db_session):
    _set_prefs(db_session, busy_windows_json='[{"start":"12:00","end":"14:00","label":"午休"}]')
    plan = planning.compute_study_plan(
        db_session, total_minutes=60, deadline=D(2026, 12, 8, 20, 0),
        start_from=D(2026, 12, 8, 11, 0),
    )
    assert plan["feasible"]
    for b in plan["blocks"]:
        overlaps_noon = (
            b["start_at"] < "2026-12-08T14:00:00" and b["end_at"] > "2026-12-08T12:00:00"
        )
        assert not overlaps_noon


def test_plan_daily_cap_spreads_across_days(db_session):
    _set_prefs(db_session, daily_max_minutes=120, block_max_minutes=120, block_min_minutes=45)
    plan = planning.compute_study_plan(
        db_session, total_minutes=300, deadline=D(2026, 12, 12, 22, 0),
        start_from=D(2026, 12, 8, 8, 0),
    )
    assert plan["feasible"]
    per_day: dict[str, int] = {}
    for b in plan["blocks"]:
        day = b["start_at"][:10]
        mins = (D.fromisoformat(b["end_at"]) - D.fromisoformat(b["start_at"])).seconds // 60
        per_day[day] = per_day.get(day, 0) + mins
    assert len(per_day) >= 3          # 300 分钟 / 每日 120 上限 -> 至少 3 天
    assert all(v <= 120 for v in per_day.values())


def test_plan_weekend_cap(db_session):
    """2026-12-12 是周六：周末上限 60 分钟，120 分钟任务当天排不下 -> 不可行。"""
    _set_prefs(db_session, daily_max_minutes=480, weekend_max_minutes=60)
    plan = planning.compute_study_plan(
        db_session, total_minutes=120, deadline=D(2026, 12, 12, 22, 0),
        start_from=D(2026, 12, 12, 9, 0),
    )
    assert plan["feasible"] is False
    assert plan["planned_minutes"] == 60


def test_plan_infeasible_deadline_too_tight(db_session):
    plan = planning.compute_study_plan(
        db_session, total_minutes=600, deadline=D(2026, 12, 8, 12, 0),
        start_from=D(2026, 12, 8, 11, 0),
    )
    assert plan["feasible"] is False
    assert plan["planned_minutes"] < 600


def test_plan_rejects_past_deadline(db_session):
    plan = planning.compute_study_plan(
        db_session, total_minutes=60, deadline=D(2020, 1, 1, 0, 0),
        start_from=D(2026, 12, 8, 9, 0),
    )
    assert plan["feasible"] is False and "error" in plan


def test_cut_blocks_even_split():
    """150 分钟缺口、块上限 120：不产出 120+废30，而是均分 75+75。"""
    blocks = planning.cut_blocks(D(2026, 12, 8, 10, 0), D(2026, 12, 8, 12, 30), 45, 120)
    lengths = [(e - s).seconds // 60 for s, e in blocks]
    assert lengths == [75, 75]


def test_cut_blocks_max_chunks():
    blocks = planning.cut_blocks(D(2026, 12, 8, 8, 0), D(2026, 12, 8, 12, 0), 45, 120)
    lengths = [(e - s).seconds // 60 for s, e in blocks]
    assert lengths == [120, 120]


def test_scan_free_slots(db_session):
    _set_prefs(db_session, sleep_end="07:00", sleep_start="23:00", busy_windows_json="[]")
    db_session.add(Event(title="课", start_at=D(2026, 12, 8, 10, 0), end_at=D(2026, 12, 8, 11, 0)))
    db_session.commit()
    wins = planning.scan_free_slots(db_session, D(2026, 12, 8, 9, 0), D(2026, 12, 8, 12, 0))
    assert [(w["start_at"], w["end_at"]) for w in wins] == [
        ("2026-12-08T09:00", "2026-12-08T10:00"),
        ("2026-12-08T11:00", "2026-12-08T12:00"),
    ]


# ---- 偏好：提议 -> 确认 -> 撤销 ----


def test_propose_preferences_accept_undo(client: TestClient, db_session):
    out = json.loads(execute_tool(
        db_session, "propose_preferences",
        json.dumps({"sleep_start": "22:30",
                    "busy_windows": [{"start": "12:00", "end": "14:00", "label": "午休"}]},
                   ensure_ascii=False),
        context={"conversation_id": None},
    ))
    assert out["proposed"] == 1
    cid = out["change_ids"][0]

    listing = client.get("/api/changes", params={"status": "pending"}).json()
    pref_change = next(c for c in listing if c["entity_type"] == "preference")
    assert pref_change["entity_snapshot"]["sleep_start"] == "23:00"  # before=默认值

    assert client.post(f"/api/changes/{cid}/accept").status_code == 200
    prefs = client.get("/api/preferences").json()
    assert prefs["sleep_start"] == "22:30"
    assert prefs["busy_windows"][0]["label"] == "午休"

    assert client.post(f"/api/changes/{cid}/undo").status_code == 200
    prefs2 = client.get("/api/preferences").json()
    assert prefs2["sleep_start"] == "23:00"
    assert prefs2["busy_windows"] == []


def test_propose_preferences_validates(db_session):
    out = json.loads(execute_tool(db_session, "propose_preferences",
                                  json.dumps({"sleep_start": "早上十点"})))
    assert out["proposed"] == 0 and out["errors"]
    out2 = json.loads(execute_tool(db_session, "propose_preferences", "{}"))
    assert out2["proposed"] == 0  # 空补丁拒绝


# ---- 学习计划：提议 -> 批量接受 ----


def test_propose_study_plan_end_to_end(client: TestClient, db_session):
    _set_prefs(db_session, daily_max_minutes=240, block_min_minutes=45, block_max_minutes=120)
    deadline = (local_now() + timedelta(days=2)).replace(hour=22, minute=0, second=0, microsecond=0)
    out = json.loads(execute_tool(
        db_session, "propose_study_plan",
        json.dumps({"task_title": "数据结构作业", "total_minutes": 120,
                    "deadline": deadline.isoformat(timespec="seconds")}, ensure_ascii=False),
        context={"conversation_id": None},
    ))
    assert out["feasible"] is True
    assert out["proposed"] >= 1
    total = sum(
        (D.fromisoformat(b["end_at"]) - D.fromisoformat(b["start_at"])).seconds // 60
        for b in out["plan_blocks"]
    )
    assert total == 120

    resp = client.post("/api/changes/accept-all", json={"ids": out["change_ids"]})
    assert resp.status_code == 200
    study = [e for e in client.get("/api/events").json() if "数据结构作业" in e["title"]]
    assert len(study) == out["proposed"]
    assert all(e["source"] == "agent" for e in study)

    for cid in out["change_ids"]:
        assert client.post(f"/api/changes/{cid}/undo").status_code == 200
    remain = [e for e in client.get("/api/events").json() if "数据结构作业" in e["title"]]
    assert remain == []


def test_propose_study_plan_infeasible_no_changes(db_session):
    deadline = local_now() + timedelta(minutes=30)
    out = json.loads(execute_tool(
        db_session, "propose_study_plan",
        json.dumps({"task_title": "不可能的任务", "total_minutes": 600,
                    "deadline": deadline.isoformat(timespec="seconds")}, ensure_ascii=False),
    ))
    assert out["feasible"] is False
    assert out["proposed"] == 0 and out["change_ids"] == []
    assert "note" in out  # 带引导话术，模型据此如实告知用户


# ---- PDF 解析 ----


def test_count_questions_heuristics():
    text = "1. 第一题\n2、第二题\n(3) 第三题\n普通说明行\nProblem 4. proof\nQuestion 5: x"
    assert count_questions(text) == 5


def test_extract_pdf_facts_blank_pages(tmp_path):
    from pypdf import PdfWriter

    w = PdfWriter()
    w.add_blank_page(width=200, height=200)
    w.add_blank_page(width=200, height=200)
    p = tmp_path / "blank.pdf"
    with open(p, "wb") as f:
        w.write(f)
    facts = extract_pdf_facts(p)
    assert facts["pages"] == 2
    assert facts["chars"] == 0
    assert facts["question_count"] == 0


def test_upload_pdf_allowed(client: TestClient, uploads_tmp):
    resp = client.post(
        "/api/uploads", files={"file": ("hw.pdf", b"%PDF-1.4 fake", "application/pdf")}
    )
    assert resp.status_code == 201
    assert resp.json()["content_type"] == "application/pdf"


def test_analyze_document_tool(client: TestClient, db_session, uploads_tmp, monkeypatch):
    monkeypatch.setattr(
        "app.services.documents.extract_pdf_facts",
        lambda path: {"pages": 3, "pages_read": 3, "chars": 900, "question_count": 5,
                      "excerpt": "1. ...", "truncated": False},
    )
    resp = client.post("/api/uploads", files={"file": ("hw.pdf", b"%PDF fake", "application/pdf")})
    up = resp.json()
    out = json.loads(
        execute_tool(db_session, "analyze_document", json.dumps({"upload_id": up["id"]}))
    )
    assert out["pages"] == 3
    assert out["question_count"] == 5
    assert "hint" in out  # 引导模型估算耗时


def test_analyze_document_rejects_image(db_session, uploads_tmp):
    png = b"\x89PNG\r\n\x1a\n fake"
    from app.services import uploads as uploads_service
    up = uploads_service.save_upload(
        db_session, filename="a.png", content_type="image/png", data=png
    )
    out = json.loads(execute_tool(db_session, "analyze_document", json.dumps({"upload_id": up.id})))
    assert "error" in out and "analyze_image" in out["error"]
