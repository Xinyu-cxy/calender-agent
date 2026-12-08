"""会话/消息持久化服务。

Agent 循环（agent/loop.py）只做编排，转录的读写都走这里；
REST 接口（历史查询）与测试也复用同一套函数。
"""
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.models import Conversation, Message, Upload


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


def get_by_channel(db: Session, channel_key: str) -> Conversation | None:
    """按渠道标识找当前活跃会话（阶段 9 企业微信）；没有返回 None。"""
    return db.query(Conversation).filter(Conversation.channel_key == channel_key).one_or_none()


def get_or_create_by_channel(db: Session, channel_key: str, first_text: str) -> Conversation:
    """按渠道标识取或建会话：同一外部用户（如 wecom:zhangsan）持续复用同一会话。"""
    conv = get_by_channel(db, channel_key)
    if conv is not None:
        return conv
    conv = Conversation(title=first_text.strip()[:20] or "新对话", channel_key=channel_key)
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return conv


def detach_channel_conversation(db: Session, channel_key: str) -> bool:
    """解绑渠道标识（「新对话」指令）：旧会话保留在历史，下一条消息开新会话。"""
    conv = get_by_channel(db, channel_key)
    if conv is None:
        return False
    conv.channel_key = None
    db.commit()
    return True


def add_message(
    db: Session,
    conversation_id: int,
    role: str,
    *,
    content: str = "",
    tool_calls_json: str | None = None,
    tool_call_id: str | None = None,
    tool_name: str | None = None,
    image_ids_json: str | None = None,
) -> Message:
    msg = Message(
        conversation_id=conversation_id,
        role=role,
        content=content,
        tool_calls_json=tool_calls_json,
        tool_call_id=tool_call_id,
        tool_name=tool_name,
        image_ids_json=image_ids_json,
    )
    db.add(msg)
    db.commit()
    db.refresh(msg)
    return msg


def get_message(db: Session, message_id: int) -> Message | None:
    return db.get(Message, message_id)


def list_messages(db: Session, conversation_id: int) -> list[Message]:
    return list(
        db.scalars(
            select(Message).where(Message.conversation_id == conversation_id).order_by(Message.id)
        )
    )


def list_messages_for_api(db: Session, conversation_id: int) -> list[dict]:
    """API 用消息列表：在 ORM 字段基础上解析附件元数据（前端按类型渲染缩略图/文件 chip）。"""
    out: list[dict] = []
    for m in list_messages(db, conversation_id):
        attachments = None
        if m.image_ids_json:
            try:
                ids = json.loads(m.image_ids_json)
            except json.JSONDecodeError:
                ids = []
            attachments = [
                {"id": up.id, "filename": up.filename, "content_type": up.content_type}
                for up in (db.get(Upload, uid) for uid in ids)
                if up is not None
            ] or None
        out.append({
            "id": m.id,
            "role": m.role,
            "content": m.content,
            "tool_calls_json": m.tool_calls_json,
            "tool_name": m.tool_name,
            "image_ids_json": m.image_ids_json,
            "attachments": attachments,
            "created_at": m.created_at,
        })
    return out


def list_conversations(db: Session) -> list[Conversation]:
    stmt = select(Conversation).order_by(
        Conversation.updated_at.desc(), Conversation.id.desc()
    )
    return list(db.scalars(stmt))


def to_llm_messages(db: Session, messages: list[Message]) -> list[dict]:
    """把数据库转录还原为 OpenAI 格式消息列表（含工具调用/结果），供下一轮请求重发。

    这就是「LLM 的记忆」的实现：记忆 = 完整历史每次重发。
    带附件的用户消息在文本后追加注记（区分图片/PDF，指明对应工具），
    让模型知道有什么可读、该用哪个工具读。
    """
    out: list[dict] = []
    for m in messages:
        if m.role == "user":
            content = m.content
            if m.image_ids_json:
                try:
                    ids = json.loads(m.image_ids_json)
                except json.JSONDecodeError:
                    ids = []
                if ids:
                    parts = []
                    for uid in ids:
                        up = db.get(Upload, uid)
                        if up is None:
                            parts.append(f"attachment_id={uid}（文件已不存在）")
                        elif up.content_type == "application/pdf":
                            parts.append(
                                f"attachment_id={uid}（PDF 文档「{up.filename}」，"
                                f"调用 analyze_document 解析）"
                            )
                        else:
                            parts.append(
                                f"attachment_id={uid}（图片「{up.filename}」，"
                                f"调用 analyze_image 识别）"
                            )
                    content += (
                        "\n\n[用户随本条消息上传了附件：" + "；".join(parts)
                        + "。必须先调用对应工具获取内容再回答。]"
                    )
            out.append({"role": "user", "content": content})
        elif m.role == "assistant":
            msg: dict = {"role": "assistant", "content": m.content or None}
            if m.tool_calls_json:
                msg["tool_calls"] = json.loads(m.tool_calls_json)
            out.append(msg)
        elif m.role == "tool":
            out.append({"role": "tool", "tool_call_id": m.tool_call_id, "content": m.content})
    return out
