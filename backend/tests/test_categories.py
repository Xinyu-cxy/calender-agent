"""分类接口测试：CRUD、重名冲突、颜色校验、删除后外键置空。"""
from fastapi.testclient import TestClient


def test_create_category(client: TestClient):
    resp = client.post("/api/categories", json={"name": "课程", "color": "#6366f1"})
    assert resp.status_code == 201
    body = resp.json()
    assert body["name"] == "课程"
    assert body["color"] == "#6366f1"
    assert body["id"] > 0


def test_create_category_default_color(client: TestClient):
    resp = client.post("/api/categories", json={"name": "随手"})
    assert resp.status_code == 201
    assert resp.json()["color"] == "#3b82f6"


def test_create_category_invalid_color_422(client: TestClient):
    resp = client.post("/api/categories", json={"name": "x", "color": "red"})
    assert resp.status_code == 422


def test_duplicate_name_409(client: TestClient):
    client.post("/api/categories", json={"name": "课程"})
    resp = client.post("/api/categories", json={"name": "课程"})
    assert resp.status_code == 409
    assert "已存在" in resp.json()["detail"]


def test_list_and_partial_update(client: TestClient):
    cat_id = client.post("/api/categories", json={"name": "课程"}).json()["id"]

    resp = client.patch(f"/api/categories/{cat_id}", json={"color": "#000000"})
    assert resp.status_code == 200
    assert resp.json()["color"] == "#000000"
    assert resp.json()["name"] == "课程"  # 没传的字段保持不变（PATCH 语义）

    items = client.get("/api/categories").json()
    assert len(items) == 1


def test_delete_category_nullifies_event_reference(client: TestClient, category_id: int):
    """删除分类不删日程：外键 ondelete=SET NULL 生效（依赖 SQLite FK PRAGMA）。"""
    event = client.post("/api/events", json={
        "title": "自习",
        "start_at": "2026-12-07T10:00:00",
        "end_at": "2026-12-07T12:00:00",
        "category_id": category_id,
    }).json()

    assert client.delete(f"/api/categories/{category_id}").status_code == 204

    after = client.get(f"/api/events/{event['id']}").json()
    assert after["category_id"] is None
    assert after["category"] is None


def test_get_missing_category_404(client: TestClient):
    assert client.get("/api/categories/999").status_code == 404
