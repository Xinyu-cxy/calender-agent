"""会话/消息持久化服务。

Agent 循环（agent/loop.py）只做编排，转录的读写都走这里；
REST 接口（历史查询）与测试也复用同一套函数。
"""
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.models import Conversation, Message


def get_conversation(db: Session, conversation_id: int) -> Conversation:
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise NotFoundError(f"会话 {conversation_id} 不存在")
    return conv


def get_or_create_conversation(
    db: Session, conversation_id: int | None, first_text: str
) -> Conversation:
    if conversation_id is not None:
        return get_conversation(db, conversation_id)
    conv = Conversation(title=first_text.strip()[:20] or "新对话")
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return conv


def add_message(
    db: Session,
    conversation_id: int,
    role: str,
    *,
    content: str = "",
    tool_calls_json: str | None = None,
    tool_call_id: str | None = None,
    tool_name: str | None = None,
) -> Message:
    msg = Message(
        conversation_id=conversation_id,
        role=role,
        content=content,
        tool_calls_json=tool_calls_json,
        tool_call_id=tool_call_id,
        tool_name=tool_name,
    )
    db.add(msg)
    db.commit()
    db.refresh(msg)
    return msg


def list_messages(db: Session, conversation_id: int) -> list[Message]:
    return list(
        db.scalars(
            select(Message).where(Message.conversation_id == conversation_id).order_by(Message.id)
        )
    )


def list_conversations(db: Session) -> list[Conversation]:
    stmt = select(Conversation).order_by(
        Conversation.updated_at.desc(), Conversation.id.desc()
    )
    return list(db.scalars(stmt))


def to_llm_messages(messages: list[Message]) -> list[dict]:
    """把数据库转录还原为 OpenAI 格式消息列表（含工具调用/结果），供下一轮请求重发。

    这就是「LLM 的记忆」的实现：记忆 = 完整历史每次重发。
    """
    out: list[dict] = []
    for m in messages:
        if m.role == "user":
            out.append({"role": "user", "content": m.content})
        elif m.role == "assistant":
            msg: dict = {"role": "assistant", "content": m.content or None}
            if m.tool_calls_json:
                msg["tool_calls"] = json.loads(m.tool_calls_json)
            out.append(msg)
        elif m.role == "tool":
            out.append({"role": "tool", "tool_call_id": m.tool_call_id, "content": m.content})
    return out
