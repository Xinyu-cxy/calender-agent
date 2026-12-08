"""企业微信「智能机器人」长连接渠道（阶段 9 v2，2026-12-08）。

为什么加这条渠道：自建应用的「接收消息 URL 回调」要求回调域名 ICP 备案主体与
企业主体一致（用户无备案域名，cpolar 隧道域名过不了审核）；而智能机器人 API 模式的
**WebSocket 长连接**由本机主动出站连接企微，官方明确「不受企业域名或 IP 限制」，
无需公网地址、无需加解密——只凭 BotID + Secret。

协议（官方文档《智能机器人长连接》）：
- 连接 wss://openws.work.weixin.qq.com，握手后发 aibot_subscribe{bot_id, secret}；
- 收消息：cmd=aibot_msg_callback，body 含 msgid/from.userid/chattype/chatid/msgtype/text.content；
- 回复：cmd=aibot_respond_msg，headers.req_id **透传回调的 req_id**，
  body.msgtype="stream" + stream{id, finish, content}——同 stream.id 先 finish=false
  创建/刷新、最后 finish=true 收尾（先推「思考中…」再推最终答复）；
- 心跳：每 30 秒 cmd=ping；断线指数退避重连；
- 每个机器人同一时间只允许一条长连接（新订阅踢旧连接）——**同时只跑一个后端实例**。

业务编排与自建应用渠道完全共用 channels/wecom.dispatch_text（指令/Agent/PendingChange
同一套），本模块只负责帧的解析与组装、连接生命周期。测试绝不连真实 WebSocket。
"""
import asyncio
import json
import logging
import uuid
from typing import Any

import httpx

from app.channels import wecom
from app.channels.wecom_crypto import decrypt_media_resource
from app.core.config import get_settings
from app.services import uploads as uploads_service

logger = logging.getLogger(__name__)

WS_URL = "wss://openws.work.weixin.qq.com"
_HEARTBEAT_SECONDS = 30  # 官方建议 30 秒
_THINKING_TEXT = "思考中…"
_NON_TEXT_HINT = (
    "目前支持文字、图片与 PDF（单聊直接发图片或 PDF 文件）；语音、视频等类型请用网页端。"
)
_SUPPORTED_TYPES = {"text", "image", "file", "mixed"}

# 魔数嗅探：不信任任何文件名/声明，只认内容本身（与 uploads 白名单联动）
_MAGIC_TYPES = (
    (b"\x89PNG", "image/png"),
    (b"\xff\xd8", "image/jpeg"),
    (b"GIF8", "image/gif"),
    (b"%PDF", "application/pdf"),
)


def sniff_content_type(data: bytes) -> str | None:
    """按文件魔数判定 MIME；不认识返回 None（拒绝入库）。"""
    for magic, ctype in _MAGIC_TYPES:
        if data.startswith(magic):
            return ctype
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def fetch_media(url: str, aeskey: str) -> bytes:
    """下载并解密多媒体资源（url 5 分钟有效、aeskey 每链接唯一）。"""
    with httpx.Client(timeout=30) as client:
        resp = client.get(url)
        resp.raise_for_status()
        raw = resp.content
    return decrypt_media_resource(raw, aeskey) if aeskey else raw


def _save_media(media: list[dict]) -> list[int]:
    """下载解密 → 魔数嗅探 → 走 uploads 同一白名单入库，返回 upload id 列表。"""
    ids: list[int] = []
    db = wecom.session_factory()
    try:
        for node in media:
            data = fetch_media(str(node.get("url")), str(node.get("aeskey") or ""))
            ctype = sniff_content_type(data)
            if ctype is None:
                raise RuntimeError("仅支持图片与 PDF 文件")
            upload = uploads_service.save_upload(
                db, filename="wecom-bot", content_type=ctype, data=data
            )
            ids.append(upload.id)
    finally:
        db.close()
    return ids


def is_configured() -> bool:
    s = get_settings()
    return bool(s.wecom_bot_id and s.wecom_bot_secret)


# ---- 帧构造（纯函数，可单测）----


def subscribe_frame() -> dict:
    s = get_settings()
    return {
        "cmd": "aibot_subscribe",
        "headers": {"req_id": uuid.uuid4().hex},
        "body": {"bot_id": s.wecom_bot_id, "secret": s.wecom_bot_secret},
    }


def ping_frame() -> dict:
    return {"cmd": "ping", "headers": {"req_id": uuid.uuid4().hex}}


def stream_frame(req_id: str, stream_id: str, content: str, *, finish: bool) -> dict:
    """流式回复帧：req_id 透传消息回调的 req_id（官方硬性要求）。"""
    return {
        "cmd": "aibot_respond_msg",
        "headers": {"req_id": req_id},
        "body": {
            "msgtype": "stream",
            "stream": {"id": stream_id, "finish": finish, "content": content},
        },
    }


def parse_callback(frame: dict) -> dict | None:
    """从 aibot_msg_callback 帧提取编排所需字段；非消息回调/缺关键字段返回 None。"""
    if frame.get("cmd") != "aibot_msg_callback":
        return None
    headers = frame.get("headers") or {}
    body = frame.get("body") or {}
    req_id = str(headers.get("req_id") or "")
    userid = str((body.get("from") or {}).get("userid") or "")
    if not req_id or not userid:
        return None
    chattype = str(body.get("chattype") or "single")
    chatid = str(body.get("chatid") or "")
    # 单聊按用户绑定会话；群聊按群绑定（群成员共享一条会话上下文）
    key = f"wecombot:{chatid}" if (chattype == "group" and chatid) else f"wecombot:{userid}"

    # 按消息类型提取文本与多媒体资源（image/file 带 url+aeskey；mixed 为图文混排列表）
    msgtype = str(body.get("msgtype") or "")
    content = ""
    media: list[dict] = []
    if msgtype == "text":
        content = str((body.get("text") or {}).get("content") or "").strip()
    elif msgtype == "image":
        node = body.get("image") or {}
        if node.get("url"):
            media.append(node)
    elif msgtype == "file":
        node = body.get("file") or {}
        if node.get("url"):
            media.append(node)
    elif msgtype == "mixed":
        parts: list[str] = []
        for item in (body.get("mixed") or {}).get("msg_item") or []:
            if item.get("msgtype") == "text":
                piece = str((item.get("text") or {}).get("content") or "").strip()
                if piece:
                    parts.append(piece)
            elif item.get("msgtype") == "image":
                node = item.get("image") or {}
                if node.get("url"):
                    media.append(node)
        content = "\n".join(parts)
    return {
        "req_id": req_id,
        "msgid": str(body.get("msgid") or req_id),
        "userid": userid,
        "channel_key": key,
        "msgtype": msgtype,
        "content": content,
        "media": media,
    }


def handle_callback(frame: dict, send_fn, dispatch_fn=None) -> None:
    """同步处理一条消息回调（线程池执行）：先推「思考中…」，跑完编排再按序推流式帧。

    send_fn(frame_dict) 必须线程安全（实现里经 loop.call_soon_threadsafe 入队）；
    dispatch_fn 可注入（测试用），默认走共用编排 wecom.dispatch_text。
    """
    info = parse_callback(frame)
    if info is None:
        return
    stream_id = uuid.uuid4().hex
    if info["msgtype"] not in _SUPPORTED_TYPES:
        send_fn(stream_frame(info["req_id"], stream_id, _NON_TEXT_HINT, finish=True))
        return
    send_fn(stream_frame(info["req_id"], stream_id, _THINKING_TEXT, finish=False))

    # 多模态：下载解密 → uploads 白名单入库 → image_ids 进 Agent（与网页端同链路）
    image_ids: list[int] = []
    if info["media"]:
        try:
            image_ids = _save_media(info["media"])
        except Exception as exc:
            logger.exception("智能机器人多媒体资源处理失败")
            detail = f"图片/PDF 处理失败：{exc}"
            send_fn(stream_frame(info["req_id"], stream_id, detail[:300], finish=True))
            return
    if not info["content"] and not image_ids:
        send_fn(
            stream_frame(
                info["req_id"], stream_id, "未识别到消息内容，请发文字、图片或 PDF。", finish=True
            )
        )
        return

    dispatch = dispatch_fn or wecom.dispatch_text
    try:
        reply = dispatch(
            info["userid"],
            info["content"],
            info["msgid"],
            channel_key=info["channel_key"],
            image_ids=image_ids or None,
        )
    except Exception as exc:  # 编排内部已兜底，这里防最后一道
        logger.exception("智能机器人渠道编排异常")
        reply = f"处理异常：{exc}"[:300]
    pieces = wecom.split_reply(reply if reply is not None else "")
    for i, piece in enumerate(pieces):
        send_fn(
            stream_frame(info["req_id"], stream_id, piece, finish=(i == len(pieces) - 1))
        )


# ---- 连接生命周期（asyncio，随 FastAPI lifespan 起停）----


async def _drain(outbox: asyncio.Queue, ws) -> None:
    """单一写者：所有出站帧经队列串行发送（业务线程只入队，不碰 ws）。"""
    while True:
        frame = await outbox.get()
        await ws.send(json.dumps(frame, ensure_ascii=False))


async def _heartbeat(outbox: asyncio.Queue) -> None:
    while True:
        await asyncio.sleep(_HEARTBEAT_SECONDS)
        await outbox.put(ping_frame())


async def _wait_subscribe_ack(ws) -> None:
    """订阅后等待首个应答帧（无 cmd 字段）；errcode 非 0 直接抛错触发重连退避。"""
    raw = await asyncio.wait_for(ws.recv(), timeout=15)
    frame = json.loads(raw)
    if frame.get("cmd"):
        raise RuntimeError(f"订阅后首帧不是应答：{frame.get('cmd')}")
    if int(frame.get("errcode", -1)) != 0:
        raise RuntimeError(f"aibot_subscribe 失败：{frame.get('errcode')} {frame.get('errmsg')}")


async def _client_once() -> None:
    import websockets  # 延迟导入：未配置渠道时不要求安装也能跑测试/启动

    loop = asyncio.get_running_loop()
    outbox: asyncio.Queue = asyncio.Queue()
    async with websockets.connect(WS_URL) as ws:
        await ws.send(json.dumps(subscribe_frame(), ensure_ascii=False))
        await _wait_subscribe_ack(ws)
        logger.info("智能机器人长连接已建立（bot_id 已订阅）")
        drainer = asyncio.create_task(_drain(outbox, ws))
        beater = asyncio.create_task(_heartbeat(outbox))
        try:
            async for raw in ws:
                frame: dict[str, Any] = json.loads(raw)
                if not frame.get("cmd"):
                    if int(frame.get("errcode", 0)) != 0:
                        logger.warning("出站帧应答失败：%s", frame.get("errmsg"))
                    continue
                if frame["cmd"] == "aibot_msg_callback":
                    # 编排是同步阻塞的（Agent 循环），丢线程池；帧经队列回写
                    def send_fn(obj: dict) -> None:
                        loop.call_soon_threadsafe(outbox.put_nowait, obj)

                    asyncio.create_task(asyncio.to_thread(handle_callback, frame, send_fn))
                else:
                    logger.debug("智能机器人事件帧：%s", frame.get("cmd"))
        finally:
            drainer.cancel()
            beater.cancel()


async def run_forever() -> None:
    """断线重连 wrapper：指数退避 3s→60s 封顶；被 cancel（停机）时安静退出。"""
    backoff = 3
    while True:
        try:
            await _client_once()
            backoff = 3  # 正常断开（如被新连接踢掉）也退避后重连
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("智能机器人长连接异常，%d 秒后重连", backoff)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 60)
