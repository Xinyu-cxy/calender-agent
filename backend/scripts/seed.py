"""种子数据：本周示例日程 + 示例待办。

按用户反馈（2026-12-05）：分类不预置——由用户在创建事件时按需新建。
因此种子数据不建分类、日程/待办也不挂分类。

用法（在 backend/ 目录）：
    .venv/Scripts/python scripts/seed.py [--force]

幂等：库中已有日程时默认跳过；--force 无条件追加一份示例数据。
"""
import sys
from datetime import datetime, timedelta
from pathlib import Path

# Windows 控制台默认 GBK 编码，强制 UTF-8 输出避免中文乱码
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")

# 以脚本方式运行时 sys.path[0] 是 scripts/，需把 backend 根目录加进来
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import func, select  # noqa: E402

from app.db.session import SessionLocal, local_now  # noqa: E402
from app.models import Event, Todo  # noqa: E402


def main(force: bool = False) -> None:
    db = SessionLocal()
    try:
        existing = db.scalar(select(func.count()).select_from(Event)) or 0
        if existing > 0 and not force:
            print(f"库中已有 {existing} 条日程，跳过种子数据（--force 强制追加）。")
            return

        today: datetime = local_now().replace(hour=0, minute=0, second=0, microsecond=0)
        monday = today - timedelta(days=today.weekday())

        def at(day_offset: int, hour: int, minute: int = 0) -> datetime:
            return monday + timedelta(days=day_offset, hours=hour, minutes=minute)

        events = [
            Event(title="高等数学", location="教三301", start_at=at(0, 8), end_at=at(0, 9, 40)),
            Event(title="数据结构", location="教二205", start_at=at(1, 10), end_at=at(1, 11, 40)),
            Event(title="线性代数", location="教一101", start_at=at(2, 14), end_at=at(2, 15, 40)),
            Event(title="数据结构", location="教二205", start_at=at(3, 10), end_at=at(3, 11, 40)),
            Event(title="组会", location="实验室", start_at=at(4, 15), end_at=at(4, 16)),
            Event(title="英语自习", start_at=at(5, 19), end_at=at(5, 21)),
        ]
        todos = [
            Todo(title="高数第三章习题", due_at=today + timedelta(days=2, hours=23),
                 estimate_minutes=120),
            Todo(title="数据结构作业2", due_at=today + timedelta(days=4, hours=23),
                 estimate_minutes=90),
            Todo(title="取快递", due_at=today + timedelta(days=1, hours=18),
                 estimate_minutes=20),
        ]
        db.add_all(events + todos)
        db.commit()
        print(f"种子数据写入完成：日程 {len(events)} 条、待办 {len(todos)} 条（分类由用户自建）。")
    finally:
        db.close()


if __name__ == "__main__":
    main(force="--force" in sys.argv)
