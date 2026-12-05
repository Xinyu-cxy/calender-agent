"""Alembic 迁移环境配置。

定制点（相对 alembic init 的模板）：
1. 数据库 URL 不在 alembic.ini 写死，而是复用应用配置（app.core.config），
   保证「迁移用的库」和「应用用的库」永远是同一个（env 驱动）；
2. import app.models 把所有表注册进 Base.metadata，autogenerate 才能对比出差异；
3. render_as_batch=True：SQLite 的 ALTER TABLE 能力残缺（不支持删列/改列），
   batch 模式让 Alembic 用「建新表-拷数据-换名」的方式安全地改表。
"""
import sys
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import engine_from_config, pool

# 支持在 backend/ 目录下直接运行 alembic 命令
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app.models  # noqa: E402,F401  # 仅为注册表定义到 Base.metadata
from app.core.config import get_settings  # noqa: E402
from app.db.session import Base  # noqa: E402

config = context.config

# 用应用配置覆盖 alembic.ini 中的占位 URL
config.set_main_option("sqlalchemy.url", get_settings().database_url)

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """离线模式：不连数据库，只生成 SQL 脚本（alembic upgrade --sql）。"""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """在线模式：连接数据库执行迁移（日常用这个）。"""
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
