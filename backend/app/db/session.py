"""数据库基础设施：Engine / SessionLocal / Base / get_db 依赖。

全项目约定：
- 所有表模型继承这里的 Base（定义在 models/ 下）；
- 业务代码通过 FastAPI 依赖注入 get_db() 获得会话，不要自己创建 SessionLocal；
- 时间统一用 local_now()（naive 本地墙上时间，决策见 docs/architecture.md 第 5 节）；
- SQLite 默认**不启用外键约束**，必须在每次连接时显式打开 PRAGMA，
  否则 ondelete="SET NULL" 等外键行为会静默失效（经典大坑）。
"""
from collections.abc import Generator
from datetime import datetime
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings

settings = get_settings()


class Base(DeclarativeBase):
    """声明式模型基类。"""


def local_now() -> datetime:
    """统一的「本地墙上时间」：单用户本地应用不做时区换算，存 naive datetime。"""
    return datetime.now()


def _ensure_sqlite_data_dir(url: str) -> None:
    """SQLite 相对路径（如 sqlite:///./data/planner.db）时确保父目录存在。"""
    prefix = "sqlite:///"
    if url.startswith(prefix):
        path = url.removeprefix(prefix)
        if path and path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)


_ensure_sqlite_data_dir(settings.database_url)

_is_sqlite = settings.database_url.startswith("sqlite")

engine = create_engine(
    settings.database_url,
    # SQLite 连接对象绑定创建线程；FastAPI 多线程处理请求，需放开此检查
    connect_args={"check_same_thread": False} if _is_sqlite else {},
)

if _is_sqlite:

    @event.listens_for(engine, "connect")
    def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def get_db() -> Generator[Session, None, None]:
    """FastAPI 依赖注入：每个请求一个会话，请求结束自动关闭。"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
