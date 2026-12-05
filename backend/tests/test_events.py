"""日程接口测试：CRUD、范围交集查询、允许重叠、时间校验、时区剥离。"""
from fastapi.testclient import TestClient


def _post_event(client: TestClient, **overrides) -> dict:
    payload = {
        "title": "数据结构",
        "start_at": "2026-12-07T10:00:00",
        "end_at": "2026-12-07T11:40:00",
        **overrides,
    }
    resp = client.post("/api/events", json=payload)
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_create_event(client: TestClient):
    body = _post_event(client, location="教二205")
    assert body["title"] == "数据结构"
    assert body["location"] == "教二205"
    assert body["start_at"].startswith("2026-12-07T10:00:00")
    assert body["source"] == "manual"


def test_create_event_rejects_bad_time_range_422(client: TestClient):
    resp = client.post("/api/events", json={
        "title": "x",
        "start_at": "2026-12-07T10:00:00",
        "end_at": "2026-12-07T09:00:00",  # 早于开始时间
    })
    assert resp.status_code == 422


def test_create_event_strips_timezone(client: TestClient):
    """带时区后缀的输入按本地墙上时间处理（剥掉 tz 存储）。"""
    body = _post_event(
        client,
        start_at="2026-12-07T10:00:00+08:00",
        end_at="2026-12-07T11:00:00+08:00",
    )
    assert "+08:00" not in body["start_at"]
    assert body["start_at"].startswith("2026-12-07T10:00:00")


def test_create_event_missing_category_404(client: TestClient):
    resp = client.post("/api/events", json={
        "title": "x",
        "start_at": "2026-12-07T10:00:00",
        "end_at": "2026-12-07T11:00:00",
        "category_id": 999,
    })
    assert resp.status_code == 404


def test_overlapping_events_allowed(client: TestClient):
    """需求明确：同一时间段允许多个日程并存（前端并排展示）。"""
    a = _post_event(client)
    b = _post_event(client, title="社团面试")
    assert a["id"] != b["id"]


def test_list_events_range_intersection(client: TestClient):
    _post_event(
        client, title="周一课", start_at="2026-12-07T08:00:00", end_at="2026-12-07T09:40:00"
    )
    _post_event(
        client, title="周二课", start_at="2026-12-08T10:00:00", end_at="2026-12-08T11:40:00"
    )
    _post_event(
        client, title="周四课", start_at="2026-12-10T14:00:00", end_at="2026-12-10T15:40:00"
    )

    # 窗口覆盖周一周二 -> 命中 2 条，按开始时间排序
    items = client.get("/api/events", params={
        "start": "2026-12-07T00:00:00", "end": "2026-12-08T23:59:59",
    }).json()
    assert [e["title"] for e in items] == ["周一课", "周二课"]

    # 窗口完全落在某日程内部 -> 交集语义仍命中
    items = client.get("/api/events", params={
        "start": "2026-12-08T10:30:00", "end": "2026-12-08T11:00:00",
    }).json()
    assert [e["title"] for e in items] == ["周二课"]

    # 窗口在空档 -> 0 条
    items = client.get("/api/events", params={
        "start": "2026-12-09T00:00:00", "end": "2026-12-09T23:59:59",
    }).json()
    assert items == []


def test_list_events_category_filter(client: TestClient, category_id: int):
    _post_event(client, title="带分类", category_id=category_id)
    _post_event(client, title="无分类")

    items = client.get("/api/events", params={"category_id": category_id}).json()
    assert [e["title"] for e in items] == ["带分类"]
    assert items[0]["category"]["name"] == "学习"  # 嵌套分类一并返回


def test_update_event_shift_time(client: TestClient):
    body = _post_event(client)
    resp = client.patch(f"/api/events/{body['id']}", json={
        "start_at": "2026-12-07T16:00:00",
        "end_at": "2026-12-07T17:00:00",
    })
    assert resp.status_code == 200
    assert resp.json()["start_at"].startswith("2026-12-07T16:00:00")


def test_update_event_end_before_start_400(client: TestClient):
    """PATCH 只传 end_at 时，service 用「新 end + 库里现有 start」合并校验 -> 400。"""
    body = _post_event(client)  # 10:00 - 11:40
    resp = client.patch(f"/api/events/{body['id']}", json={"end_at": "2026-12-07T09:00:00"})
    assert resp.status_code == 400


def test_delete_event(client: TestClient):
    body = _post_event(client)
    assert client.delete(f"/api/events/{body['id']}").status_code == 204
    assert client.get(f"/api/events/{body['id']}").status_code == 404
