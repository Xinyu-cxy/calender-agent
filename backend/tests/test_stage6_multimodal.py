"""阶段 6：图片上传、视觉解析、课表展开与批量提议/接受/撤销、带图对话全链路。

视觉模型在测试中一律 mock（monkeypatch llm.call_vision），不真实调用；
真实 qwen-vl 效果在开发环境手动验收。
"""
import base64
import json
from datetime import date

from fastapi.testclient import TestClient

import app.agent.loop as loop_module
from app.agent import vision
from app.agent.tools import execute_tool
from app.models import Event, EventSeries
from app.services.series import expand_patterns
from tests.test_chat_stream import FakeClient, _chunk, _frag

# 1x1 透明 PNG（合法图片文件的最小字节序列）
PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


# uploads_tmp 夹具在 conftest.py（test_planning.py 也用）

# ---- 系列展开算法（纯函数，日期确定性计算）----


def test_expand_weekly_all():
    patterns = [
        {"title": "高数", "weekday": 1, "start_time": "08:00", "end_time": "09:40",
         "location": "教三301"},
    ]
    # 2026-09-07 是周一；到 09-20 恰好两周 -> 2 个周一
    out = expand_patterns(date(2026, 9, 7), date(2026, 9, 20), patterns)
    assert len(out) == 2
    assert out[0]["start_at"].isoformat() == "2026-09-07T08:00:00"
    assert out[1]["start_at"].isoformat() == "2026-09-14T08:00:00"
    assert out[0]["location"] == "教三301"


def test_expand_odd_even_parity():
    """单双周口径：从 term_start 起每 7 天为一周，第 1 周为单周。"""
    patterns = [
        {"title": "单周课", "weekday": 1, "start_time": "10:00", "end_time": "11:40",
         "weeks_parity": "odd"},
        {"title": "双周课", "weekday": 1, "start_time": "14:00", "end_time": "15:40",
         "weeks_parity": "even"},
    ]
    out = expand_patterns(date(2026, 9, 7), date(2026, 9, 28), patterns)  # 4 周
    odd = [i["start_at"].date().isoformat() for i in out if i["title"] == "单周课"]
    even = [i["start_at"].date().isoformat() for i in out if i["title"] == "双周课"]
    assert odd == ["2026-09-07", "2026-09-21"]
    assert even == ["2026-09-14", "2026-09-28"]


def test_expand_skips_invalid_patterns():
    bad_time = [{"title": "x", "weekday": 3, "start_time": "不是时间", "end_time": "10:00"}]
    assert expand_patterns(date(2026, 9, 7), date(2026, 9, 13), bad_time) == []
    overnight = [{"title": "x", "weekday": 3, "start_time": "20:00", "end_time": "08:00"}]
    assert expand_patterns(date(2026, 9, 7), date(2026, 9, 13), overnight) == []
    assert expand_patterns(date(2026, 9, 7), date(2026, 9, 1), []) == []  # 止早于起


def test_expand_exclude_dates():
    """单日停课/放假整天跳过（运动会场景）：被排除日不产生任何实例，其余照常。"""
    patterns = [
        {"title": "高数", "weekday": 1, "start_time": "08:00", "end_time": "09:40"},
        {"title": "英语", "weekday": 3, "start_time": "10:00", "end_time": "11:40"},
    ]
    # 09-07 周一、09-09 周三、09-14 周一、09-16 周三 → 不排除是 4 节
    out = expand_patterns(
        date(2026, 9, 7),
        date(2026, 9, 20),
        patterns,
        exclude_dates={date(2026, 9, 9)},
    )
    dates = sorted(i["start_at"].date().isoformat() for i in out)
    assert dates == ["2026-09-07", "2026-09-14", "2026-09-16"]


# ---- 视觉结果解析（不真调 VL 模型）----


def test_parse_extraction_plain_json():
    raw = ('{"image_type":"notice","events":[{"title":"评审会","date":"2026-12-10",'
           '"start_time":"14:00","end_time":"16:00","location":"301"}],'
           '"term_hint":null,"uncertain":[]}')
    out = vision.parse_extraction(raw)
    assert out["image_type"] == "notice"
    assert out["events"][0]["title"] == "评审会"


def test_parse_extraction_tolerates_fences_and_prose():
    raw = '好的！识别结果如下：\n```json\n{"image_type":"timetable","events":[]}\n```\n希望有帮助。'
    out = vision.parse_extraction(raw)
    assert out["image_type"] == "timetable"


def test_parse_extraction_rejects_garbage():
    assert "error" in vision.parse_extraction("完全不是 JSON")
    assert "error" in vision.parse_extraction('{"image_type":"不存在的类型","events":[]}')


# ---- 上传接口 ----


def test_upload_and_fetch_image(client: TestClient, uploads_tmp):
    resp = client.post("/api/uploads", files={"file": ("通知.png", PNG_1PX, "image/png")})
    assert resp.status_code == 201
    body = resp.json()
    assert body["id"] > 0
    assert body["content_type"] == "image/png"
    assert body["filename"] == "通知.png"

    got = client.get(f"/api/uploads/{body['id']}")
    assert got.status_code == 200
    assert got.content == PNG_1PX


def test_upload_rejects_non_image(client: TestClient, uploads_tmp):
    resp = client.post(
        "/api/uploads", files={"file": ("evil.exe", b"MZ\x90\x00", "application/octet-stream")}
    )
    assert resp.status_code == 400


def test_upload_rejects_empty_file(client: TestClient, uploads_tmp):
    resp = client.post("/api/uploads", files={"file": ("a.png", b"", "image/png")})
    assert resp.status_code == 400


# ---- analyze_image 工具（mock VL 层）----


def test_analyze_image_tool(client: TestClient, db_session, uploads_tmp, monkeypatch):
    up = client.post("/api/uploads", files={"file": ("t.png", PNG_1PX, "image/png")}).json()
    monkeypatch.setattr(
        "app.agent.llm.call_vision",
        lambda b64, mime, prompt: '{"image_type":"notice","events":[{"title":"评审会",'
                                  '"date":"2026-12-10","start_time":"14:00","end_time":"16:00",'
                                  '"location":"301","weeks_parity":"all"}],"term_hint":null,'
                                  '"uncertain":[]}',
    )
    out = json.loads(execute_tool(db_session, "analyze_image", json.dumps({"image_id": up["id"]})))
    assert out["image_type"] == "notice"
    assert out["events"][0]["title"] == "评审会"


def test_analyze_image_missing_upload(db_session):
    out = json.loads(execute_tool(db_session, "analyze_image", '{"image_id": 999}'))
    assert "error" in out


# ---- 课表批量提议 -> 接受 -> 撤销 ----


SERIES_ARGS = {
    "series_name": "2026秋季课表",
    "term_start": "2026-09-07",
    "term_end": "2026-09-20",  # 两周
    "patterns": [
        {"title": "高数", "weekday": 1, "start_time": "08:00", "end_time": "09:40",
         "location": "教三301"},
        {"title": "数据结构", "weekday": 3, "start_time": "10:00", "end_time": "11:40"},
        {"title": "体育", "weekday": 5, "start_time": "14:00", "end_time": "15:40",
         "weeks_parity": "odd"},
    ],
}


def test_propose_series_accept_undo(client: TestClient, db_session):
    out = json.loads(execute_tool(
        db_session, "propose_series_events", json.dumps(SERIES_ARGS, ensure_ascii=False)
    ))
    assert out["proposed"] == 1
    # 两周：高数2 + 数据结构2 + 体育1（仅单周）= 5 节
    assert out["instance_count"] == 5
    cid = out["change_ids"][0]

    # 列表接口带实时展开的预览实例（前端渲染虚线块的数据源）
    listing = client.get("/api/changes", params={"status": "pending"}).json()
    series_change = next(c for c in listing if c["entity_type"] == "series")
    assert len(series_change["preview_events"]) == 5

    # 接受：整组写入，全部 source=agent 且归入同一 series
    assert client.post(f"/api/changes/{cid}/accept").status_code == 200
    assert db_session.query(EventSeries).count() == 1
    events = db_session.query(Event).all()
    assert len(events) == 5
    assert all(e.source == "agent" and e.series_id is not None for e in events)

    # 撤销：整组删除
    assert client.post(f"/api/changes/{cid}/undo").status_code == 200
    assert db_session.query(Event).count() == 0
    assert db_session.query(EventSeries).count() == 0


def test_propose_series_assigns_existing_category(client: TestClient, db_session):
    category_response = client.post(
        "/api/categories", json={"name": "课程", "color": "#5b5bd6"}
    )
    assert category_response.status_code == 201
    category_id = category_response.json()["id"]
    out = json.loads(
        execute_tool(
            db_session,
            "propose_series_events",
            json.dumps({**SERIES_ARGS, "category_id": category_id}, ensure_ascii=False),
        )
    )
    assert out["proposed"] == 1
    change_id = out["change_ids"][0]

    pending = client.get("/api/changes", params={"status": "pending"}).json()
    series_change = next(change for change in pending if change["id"] == change_id)
    assert all(
        event["category_id"] == category_id for event in series_change["preview_events"]
    )
    assert out["category_id"] == category_id
    assert out["category_name"] == "课程"

    assert client.post(f"/api/changes/{change_id}/accept").status_code == 200
    events = db_session.query(Event).all()
    assert len(events) == 5
    assert all(event.category_id == category_id for event in events)


def test_propose_series_without_category_stays_uncategorized_even_if_course_category_exists(
    client: TestClient, db_session
):
    category_response = client.post(
        "/api/categories", json={"name": "课程", "color": "#5b5bd6"}
    )
    assert category_response.status_code == 201

    out = json.loads(
        execute_tool(db_session, "propose_series_events", json.dumps(SERIES_ARGS))
    )
    assert out["proposed"] == 1
    assert out["category_id"] is None
    change_id = out["change_ids"][0]

    pending = client.get("/api/changes", params={"status": "pending"}).json()
    series_change = next(change for change in pending if change["id"] == change_id)
    assert all(event["category_id"] is None for event in series_change["preview_events"])

    assert client.post(f"/api/changes/{change_id}/accept").status_code == 200
    events = db_session.query(Event).all()
    assert all(event.category_id is None for event in events)


def test_propose_series_validation(db_session):
    bad_range = json.loads(execute_tool(db_session, "propose_series_events", json.dumps({
        "series_name": "x", "term_start": "2026-09-07", "term_end": "2026-09-01",
        "patterns": [{"title": "y", "weekday": 1, "start_time": "08:00", "end_time": "09:00"}],
    })))
    assert bad_range["proposed"] == 0 and bad_range["errors"]

    # 范围内没有匹配的星期 -> 展开 0 节，明确报错而不是静默生成空批次
    empty = json.loads(execute_tool(db_session, "propose_series_events", json.dumps({
        "series_name": "x", "term_start": "2026-09-07", "term_end": "2026-09-11",
        "patterns": [{"title": "y", "weekday": 7, "start_time": "08:00", "end_time": "09:00"}],
    }, ensure_ascii=False)))
    assert empty["proposed"] == 0
    assert "展开" in empty["errors"][0]["error"]


def test_propose_series_exclude_dates_roundtrip(client: TestClient, db_session):
    """exclude_dates 随 payload 持久化：提议试算 / 预览 / 接受三处展开口径一致。

    真实场景（2026-12-08 用户反馈）：校历识别出运动会单日停课，
    必须在同一轮提议里排除，而不是导入后让用户手动删。
    """
    args = {
        **SERIES_ARGS,
        # SERIES_ARGS 两周共 5 节；排除 09-09（周三，数据结构那天）→ 4 节
        "exclude_dates": ["2026-09-09"],
    }
    out = json.loads(execute_tool(
        db_session, "propose_series_events", json.dumps(args, ensure_ascii=False)
    ))
    assert out["proposed"] == 1
    assert out["instance_count"] == 4
    cid = out["change_ids"][0]

    listing = client.get("/api/changes", params={"status": "pending"}).json()
    series_change = next(c for c in listing if c["id"] == cid)
    assert len(series_change["preview_events"]) == 4
    assert all(not p["start_at"].startswith("2026-09-09") for p in series_change["preview_events"])

    # 接受：payload 往返（date → 字符串 → date）后排除仍生效
    assert client.post(f"/api/changes/{cid}/accept").status_code == 200
    events = db_session.query(Event).all()
    assert len(events) == 4
    assert not any(e.start_at.date() == date(2026, 9, 9) for e in events)


def test_propose_series_exclude_dates_invalid(db_session):
    """非法日期格式走参数校验失败路径，不生成变更。"""
    bad = json.loads(execute_tool(db_session, "propose_series_events", json.dumps({
        **SERIES_ARGS, "exclude_dates": ["不是日期"],
    }, ensure_ascii=False)))
    assert bad["proposed"] == 0 and bad["errors"]


# ---- 带图片的对话全链路（假 LLM：analyze_image -> propose -> 预览）----


def test_chat_with_image_full_chain(client: TestClient, db_session, uploads_tmp, monkeypatch):
    up = client.post("/api/uploads", files={"file": ("n.png", PNG_1PX, "image/png")}).json()
    vision_json = json.dumps({
        "image_type": "notice",
        "events": [{"title": "项目评审会", "date": "2026-12-10", "start_time": "14:00",
                    "end_time": "16:00", "location": "301会议室", "weeks_parity": "all",
                    "notes": ""}],
        "term_hint": None,
        "uncertain": [],
    }, ensure_ascii=False)
    propose_args = json.dumps({"changes": [{
        "operation": "create", "title": "项目评审会",
        "start_at": "2026-12-10T14:00:00", "end_at": "2026-12-10T16:00:00",
        "location": "301会议室",
    }]}, ensure_ascii=False)

    round1 = [_chunk(tool_calls=[_frag(
        0, frag_id="v1", name="analyze_image", arguments=json.dumps({"image_id": up["id"]})
    )])]
    round2 = [_chunk(tool_calls=[_frag(
        0, frag_id="p1", name="propose_event_changes", arguments=propose_args
    )])]
    round3 = [_chunk(content="已识别会议通知并生成预览，请在日历确认。")]
    fake = FakeClient([round1, round2, round3])
    monkeypatch.setattr(loop_module.llm, "get_llm_client", lambda: fake)
    monkeypatch.setattr("app.agent.llm.call_vision", lambda b64, mime, prompt: vision_json)

    stream = loop_module.agent_stream(
        None, "图里是个会议通知，帮我加到日历", image_ids=[up["id"]]
    )
    chunks = []
    for chunk in stream:
        chunks.append(chunk)
        if "event: changes_proposed" in chunk:
            break
    proposal = next(chunk for chunk in chunks if "event: changes_proposed" in chunk)
    change_id = json.loads(proposal.split("data: ", 1)[1])["change_ids"][0]
    assert client.post(f"/api/changes/{change_id}/accept").status_code == 200
    chunks.extend(stream)
    body = "".join(chunks)
    stream.close()

    assert "event: changes_proposed" in body

    # 第一轮：用户消息带图片注记（引导模型调 analyze_image）
    first = fake.chat.completions.received[0]
    user_msg = first["messages"][1]
    assert "analyze_image" in user_msg["content"]
    assert str(up["id"]) in user_msg["content"]

    # 第二轮：analyze_image 的结构化结果已回填进上下文
    second = fake.chat.completions.received[1]
    tool_msg = next(m for m in second["messages"] if m["role"] == "tool")
    assert "项目评审会" in tool_msg["content"]

    # 选择接受后才写入日历，Agent 随后生成最终回复
    events = db_session.query(Event).all()
    assert len(events) == 1
    assert events[0].title == "项目评审会"


def test_llm_messages_replay_keeps_image_annotation(db_session):
    """历史回放（下一轮对话）时，附件注记要能还原并按类型指路工具。"""
    from app.models import Upload
    from app.services import chat as chat_service

    img = Upload(filename="课表.png", content_type="image/png", size_bytes=1, path="x.png")
    doc = Upload(filename="作业.pdf", content_type="application/pdf", size_bytes=1, path="x.pdf")
    db_session.add_all([img, doc])
    db_session.commit()

    conv = chat_service.get_or_create_conversation(db_session, None, "hi")
    chat_service.add_message(
        db_session, conv.id, "user", content="看看这些",
        image_ids_json=f"[{img.id}, {doc.id}]",
    )
    msgs = chat_service.to_llm_messages(db_session, chat_service.list_messages(db_session, conv.id))
    assert "analyze_image" in msgs[0]["content"]
    assert "analyze_document" in msgs[0]["content"]  # PDF 指向文档工具
    assert str(img.id) in msgs[0]["content"]
