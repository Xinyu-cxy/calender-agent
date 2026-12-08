"""测试夹具：独立内存 SQLite + FastAPI 依赖覆盖 + Agent 会话工厂替换。

要点：
- 每个测试用例一个全新的内存库（StaticPool 保证同一连接贯穿整个用例），
  测完即弃，绝不碰开发库 data/planner.db；
- app.dependency_overrides 把 get_db 换成测试会话——FastAPI 测试的标准做法；
- Agent 循环（agent/loop.py）在流式响应里通过模块级 session_factory 自开会话，
  测试把它 monkeypatch 成绑定同一内存引擎的 sessionmaker——
  这样被测的 Agent 代码走的是与生产完全一致的路径，只是数据库换成了内存库。
"""
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy import event as sa_event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.agent.loop as loop_module
import app.channels.wecom_bot as wecom_bot_module
from app.db.session import Base, get_db
from app.main import app


@pytest.fixture()
def db_engine() -> Generator[Engine, None, None]:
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

    Base.metadata.create_all(engine)  # 测试里直接建表，不走 Alembic（迁移另有校验）
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture()
def db_session_factory(db_engine: Engine):
    """绑定内存引擎的会话工厂：给 Agent 循环的 monkeypatch 用。"""
    return sessionmaker(bind=db_engine, autoflush=False)


@pytest.fixture()
def db_session(db_session_factory) -> Generator[Session, None, None]:
    session = db_session_factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def client(
    db_session: Session, db_session_factory, monkeypatch
) -> Generator[TestClient, None, None]:
    def _override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    # Agent 循环自开的会话也指向同一个内存库（StaticPool 同一连接，串行使用无冲突）
    monkeypatch.setattr(loop_module, "session_factory", db_session_factory)
    # 测试绝不启动智能机器人长连接客户端：开发机 .env 已配真凭证，TestClient 的
    # lifespan 会真去订阅——而每个机器人仅一条长连接，测试订阅会踢掉用户的生产连接
    monkeypatch.setattr(wecom_bot_module, "is_configured", lambda: False)
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture()
def category_id(client: TestClient) -> int:
    """便利夹具：预置一个「学习」分类，返回其 id。"""
    resp = client.post("/api/categories", json={"name": "学习", "color": "#10b981"})
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


@pytest.fixture()
def uploads_tmp(tmp_path, monkeypatch):
    """把上传目录指到 pytest 临时目录，测试不污染开发数据。"""
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "uploads_dir", str(tmp_path))
    return tmp_path
