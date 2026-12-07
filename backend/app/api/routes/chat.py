"""Agent 对话接口：SSE 流式。

为什么用 SSE 而不是 WebSocket（docs/architecture.md 6.5 节）：
对话是「服务端 → 客户端」的单向推送，SSE 就是普通 HTTP 响应
（text/event-stream），FastAPI 原生支持、nginx/Vite 代理直接可转、
浏览器自带断线重连语义；WebSocket 的双向能力这里用不上。

注意：浏览器原生 EventSource 只支持 GET，所以前端用 fetch POST
手动读取并解析 SSE 流（见 frontend/src/features/copilot/）。
"""
from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.agent.loop import agent_stream
from app.db.session import get_db
from app.schemas.chat import ChatRequest, ConversationRead, MessageRead
from app.services import chat as chat_service

router = APIRouter(prefix="/api", tags=["chat"])


@router.post("/chat")
def chat(payload: ChatRequest):
    # agent_stream 内部自管数据库会话（流式响应生命周期与 Depends 会话不同步）
    return StreamingResponse(
        agent_stream(
            payload.conversation_id,
            payload.message,
            auto_mode=payload.auto_mode,
            image_ids=payload.image_ids,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",  # 禁用 nginx 缓冲（nginx.conf 里也有配置，双保险）
        },
    )


@router.get("/conversations", response_model=list[ConversationRead])
def list_conversations(db: Session = Depends(get_db)):
    return chat_service.list_conversations(db)


@router.get("/conversations/{conversation_id}/messages", response_model=list[MessageRead])
def list_messages(conversation_id: int, db: Session = Depends(get_db)):
    chat_service.get_conversation(db, conversation_id)  # 不存在则 404
    return chat_service.list_messages_for_api(db, conversation_id)
