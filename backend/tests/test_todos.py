"""待办接口测试：默认值、Literal 校验、状态过滤、DDL 排序。"""
from fastapi.testclient import TestClient


def test_create_todo_defaults(client: TestClient):
    resp = client.post("/api/todos", json={"title": "取快递"})
    assert resp.status_code == 201
    body = resp.json()
    assert body["status"] == "pending"
    assert body["due_at"] is None
    assert body["source"] == "manual"


def test_update_todo_invalid_status_422(client: TestClient):
    body = client.post("/api/todos", json={"title": "x"}).json()
    resp = client.patch(f"/api/todos/{body['id']}", json={"status": "archived"})
    assert resp.status_code == 422  # Literal 类型直接拒绝非法枚举值


def test_list_todos_status_filter_and_due_order(client: TestClient):
    client.post("/api/todos", json={"title": "无DDL"})
    client.post("/api/todos", json={"title": "晚DDL", "due_at": "2026-12-20T23:00:00"})
    client.post("/api/todos", json={"title": "早DDL", "due_at": "2026-12-10T23:00:00"})
    done = client.post("/api/todos", json={"title": "已完成"})
    client.patch(f"/api/todos/{done.json()['id']}", json={"status": "done"})

    # 默认：DDL 升序、无 DDL 排最后（同为 null 时按创建顺序）
    all_items = client.get("/api/todos").json()
    assert [t["title"] for t in all_items] == ["早DDL", "晚DDL", "无DDL", "已完成"]

    pending = client.get("/api/todos", params={"status": "pending"}).json()
    assert [t["title"] for t in pending] == ["早DDL", "晚DDL", "无DDL"]

    done_items = client.get("/api/todos", params={"status": "done"}).json()
    assert [t["title"] for t in done_items] == ["已完成"]


def test_update_todo_partial(client: TestClient):
    body = client.post("/api/todos", json={"title": "复习高数"}).json()
    resp = client.patch(
        f"/api/todos/{body['id']}", json={"estimate_minutes": 120, "description": "第三章"}
    )
    assert resp.status_code == 200
    assert resp.json()["estimate_minutes"] == 120
    assert resp.json()["description"] == "第三章"
    assert resp.json()["title"] == "复习高数"  # 未传字段不变


def test_delete_todo(client: TestClient):
    body = client.post("/api/todos", json={"title": "x"}).json()
    assert client.delete(f"/api/todos/{body['id']}").status_code == 204
    assert client.get(f"/api/todos/{body['id']}").status_code == 404
