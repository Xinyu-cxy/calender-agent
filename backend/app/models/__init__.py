"""SQLAlchemy ORM 模型。

注意：所有模型模块都必须在这里 import——Alembic autogenerate 与
Base.metadata.create_all 都是通过扫描 Base.metadata 发现表定义的，
模型文件如果没被 import 过，它就"看不见"那张表，迁移会漏表。
"""
from app.models.category import Category
from app.models.conversation import Conversation, Message
from app.models.event import Event, EventSeries
from app.models.pending_change import PendingChange
from app.models.preference import UserPreference
from app.models.todo import Todo
from app.models.upload import Upload

__all__ = [
    "Category",
    "Conversation",
    "Event",
    "EventSeries",
    "Message",
    "PendingChange",
    "Todo",
    "Upload",
    "UserPreference",
]
