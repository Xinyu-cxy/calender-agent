"""测试夹具：独立的内存 SQLite + FastAPI 依赖覆盖。

要点：
- 每个测试用例一个全新的内存库（StaticPool 保证同一连接贯穿整个用例），
  测完即弃，绝不碰开发库 data/planner.db；
- app.dependency_overrides 把 get_db 换成测试会话——这是 FastAPI 测试的
  标准做法，被测代码零改动。
"""
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy import event as sa_event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import Base, get_db
from app.main import app


@pytest.fixture()
def db_session() -> Generator[Session, None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @sa_event.listens_for(engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)  # 测试里直接建表，不走 Alembic（迁移本身另有校验）
    session = sessionmaker(bind=engine, autoflush=False)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture()
def client(db_session: Session) -> Generator[TestClient, None, None]:
    def _override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture()
def category_id(client: TestClient) -> int:
    """便利夹具：预置一个「学习」分类，返回其 id。"""
    resp = client.post("/api/categories", json={"name": "学习", "color": "#10b981"})
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]
