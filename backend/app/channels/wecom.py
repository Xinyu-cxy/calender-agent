"""企业微信渠道编排（阶段 9）：回调收消息 → 驱动同一个 Agent 循环 → 主动推送回复。

设计要点（渠道无关原则：复用 Web 端完全相同的 agent_stream 与 services，不另写 Agent 逻辑）：

1. **5 秒时限**：企业微信要求回调快速响应否则重推，路由立即回 200 空串，
   消息处理放 BackgroundTasks（Starlette 把同步任务放线程池执行，
   与 agent_stream 的同步生成器 + 同步 SQLite 会话模式一致，check_same_thread 已关）；
2. **去重**：企业微信对超时消息最多重推 3 次，按 MsgId 做进程内 LRU 去重（线程安全）；
3. **人机协同不降级**：渠道走确认模式（auto_mode=False），AI 提议变更后回复提示，
   用户回「确认/拒绝」→ services/changes.py 同一 PendingChange 通道（审计与撤销保留）；
   批量接受显式传 ids（阶段 7 教训）；
4. **会话连续性**：Conversation.channel_key = "wecom:<FromUserName>"（持久化，跨重启），
   「新对话」命令解绑 channel_key，旧会话保留在历史里；
5. **主动发消息**：message/send API，access_token 进程内缓存、提前 5 分钟过期；
   长回复按 ≤600 字分段（企业微信文本上限 2048 字节，中文 3 字节/字）。

测试约定（与 Agent 层一致）：monkeypatch 本模块 send_text（记录不外发）与
session_factory（内存库）；agent 部分沿用 loop_module.llm.get_llm_client 假客户端。
"""
import json
import logging
import threading
import time
from collections import OrderedDict

import httpx

from app.agent.loop import agent_stream
from app.channels.wecom_crypto import WeComCrypto, parse_message_xml
from app.core.config import get_settings
from app.db.session import SessionLocal
from app.models import PendingChange
from app.services import changes as changes_service
from app.services import chat as chat_service

logger = logging.getLogger(__name__)

# 会话工厂：测试 monkeypatch 成内存库 sessionmaker（与 agent/loop.py 同约定）
session_factory = SessionLocal

_REPLY_MAX_CHARS = 600  # 单条消息字符数上限（2048 字节 ÷ 3 字节每汉字，留余量）
_REPLY_MAX_COUNT = 4  # 一次回复最多拆几条，超出截断
_DEDUP_TTL = 600  # MsgId 去重窗口（秒），覆盖企业微信几分钟内的重推
_DEDUP_MAX = 1024

_HELP_BASE = (
    "这里是 AI 日程助手，直接用自然语言发消息即可，例如：\n"
    "· 明天下午三点加一个项目评审会\n"
    "· 我这周有哪些安排\n"
    "· 下周三晚上有空吗\n"
)


def _help_text() -> str:
    """帮助文案随工作模式自适应：自动模式不再承诺「回复确认」那套流程。"""
    if get_settings().wecom_auto_mode:
        return _HELP_BASE + (
            "\n变更生成后默认自动生效，反悔可到网页端侧边栏「最近已应用」撤销。"
            "\n回复「新对话」= 清空上下文重新开始。"
            "\n图片、PDF 等多模态能力请使用网页端。"
        )
    return _HELP_BASE + (
        "\nAI 生成日程/待办变更后会先请你确认：\n"
        "· 回复「确认」= 全部写入日历\n"
        "· 回复「拒绝」= 丢弃这批变更\n"
        "· 回复「新对话」= 清空上下文重新开始\n"
        "\n"
        "图片、PDF 等多模态能力请使用网页端。"
    )

_NEW_COMMANDS = {"新对话", "/new"}
_ACCEPT_COMMANDS = {"确认", "接受", "全部接受", "/accept"}
_REJECT_COMMANDS = {"拒绝", "/reject"}
_HELP_COMMANDS = {"帮助", "/help", "help"}

# MsgId 去重（进程内 LRU；重启清零无害——重推窗口只有几分钟）
_seen_ids: OrderedDict[str, float] = OrderedDict()
_seen_lock = threading.Lock()

# access_token 缓存（进程内；提前 300 秒过期避免边界失效）
_token_cache: dict = {"token": "", "expires_at": 0.0}
_token_lock = threading.Lock()


class WecomNotConfiguredError(Exception):
    """企业微信凭证未配置完整（路由层据此返回 404）。"""


def is_configured() -> bool:
    """回调验签所需的三项配置齐全即视为渠道启用（发消息另需 Secret/AgentId）。"""
    s = get_settings()
    return bool(s.wecom_corp_id and s.wecom_token and s.wecom_encoding_aes_key)


def get_crypto() -> WeComCrypto:
    if not is_configured():
        raise WecomNotConfiguredError(
            "企业微信渠道未配置（WECOM_CORP_ID / WECOM_TOKEN / WECOM_ENCODING_AES_KEY）"
        )
    s = get_settings()
    return WeComCrypto(s.wecom_token, s.wecom_encoding_aes_key, s.wecom_corp_id)


# ---- 纯函数：去重 / 分段 / 回复拼装（各自有单测）----


def is_duplicate_msg(msg_id: str) -> bool:
    """MsgId 首次出现返回 False 并登记；重复出现返回 True（企业微信重推去重）。"""
    if not msg_id:
        return False
    now = time.time()
    with _seen_lock:
        while _seen_ids:
            oldest, ts = next(iter(_seen_ids.items()))
            if now - ts > _DEDUP_TTL or len(_seen_ids) > _DEDUP_MAX:
                _seen_ids.pop(oldest)
            else:
                break
        if msg_id in _seen_ids:
            return True
        _seen_ids[msg_id] = now
        return False


def split_reply(text: str) -> list[str]:
    """把长回复切成 ≤_REPLY_MAX_CHARS 的多段；超长硬切，段数封顶后加省略号。"""
    if not text:
        return [""]
    pieces: list[str] = []
    cur = ""
    for line in text.split("\n"):
        while len(line) > _REPLY_MAX_CHARS:
            if cur:
                pieces.append(cur)
                cur = ""
            pieces.append(line[:_REPLY_MAX_CHARS])
            line = line[_REPLY_MAX_CHARS:]
        candidate = f"{cur}\n{line}" if cur else line
        if cur and len(candidate) > _REPLY_MAX_CHARS:
            pieces.append(cur)
            cur = line
        else:
            cur = candidate
    if cur:
        pieces.append(cur)
    if len(pieces) > _REPLY_MAX_COUNT:
        pieces = pieces[:_REPLY_MAX_COUNT]
        pieces[-1] = pieces[-1][:-1] + "…"
    return pieces


def assemble_reply(text: str, asks: list[dict], proposed: int, applied: int) -> str:
    """正文 + 澄清问题（选项转编号文字）+ 变更确认提示，拼成单条回复。"""
    blocks = [text] if text else []
    for ask in asks:
        lines = [str(ask.get("question", ""))]
        options = ask.get("options") or []
        lines += [f"{i}. {opt}" for i, opt in enumerate(options, 1)]
        if options:
            lines.append("（直接回复选项文字即可）")
        blocks.append("\n".join(lines))
    if proposed:
        blocks.append(f"已生成 {proposed} 条变更提议，回复「确认」全部写入，回复「拒绝」放弃。")
    if applied:
        blocks.append(f"已自动应用 {applied} 条变更（可在网页端撤销）。")
    return "\n\n".join(blocks) or "（本轮没有返回内容，请换个说法再试）"


# ---- 主动发消息（企业微信 API）----


def _get_access_token(client: httpx.Client) -> str:
    s = get_settings()
    now = time.time()
    with _token_lock:
        if _token_cache["token"] and now < float(_token_cache["expires_at"]):
            return str(_token_cache["token"])
        resp = client.get(
            f"{s.wecom_api_base}/cgi-bin/gettoken",
            params={"corpid": s.wecom_corp_id, "corpsecret": s.wecom_secret},
        )
        data = resp.json()
        if data.get("errcode") != 0:
            raise RuntimeError(
                f"企业微信 gettoken 失败：{data.get('errcode')} {data.get('errmsg')}"
            )
        _token_cache["token"] = str(data["access_token"])
        _token_cache["expires_at"] = now + max(int(data.get("expires_in", 7200)) - 300, 60)
        return _token_cache["token"]


def send_text(to_user: str, content: str) -> None:
    """主动发送应用消息（text）。长文自动分段，最多 _REPLY_MAX_COUNT 条。"""
    s = get_settings()
    if not (s.wecom_secret and s.wecom_agent_id):
        raise WecomNotConfiguredError("企业微信应用 Secret/AgentId 未配置，无法主动发消息")
    with httpx.Client(timeout=10) as client:
        token = _get_access_token(client)
        for piece in split_reply(content):
            resp = client.post(
                f"{s.wecom_api_base}/cgi-bin/message/send",
                params={"access_token": token},
                json={
                    "touser": to_user,
                    "msgtype": "text",
                    "agentid": s.wecom_agent_id,
                    "text": {"content": piece},
                    "safe": 0,
                },
            )
            data = resp.json()
            if data.get("errcode") != 0:
                raise RuntimeError(
                    f"企业微信 message/send 失败：{data.get('errcode')} {data.get('errmsg')}"
                )


def _safe_send(to_user: str, text: str) -> None:
    """后台任务里的发送兜底：失败只记日志，绝不向已回 200 的回调抛异常。"""
    try:
        send_text(to_user, text)
    except Exception:
        logger.exception("企业微信消息发送失败 to=%s", to_user)


# ---- Agent 轮次：消费 SSE 事件流，合并为一条文本回复 ----


def _iter_sse(frame: str):
    """解析 loop 产出的单帧 SSE 报文（event: X / data: json），yield (event, data)。"""
    event = ""
    for line in frame.splitlines():
        if line.startswith("event: "):
            event = line[len("event: ") :]
        elif line.startswith("data: "):
            try:
                yield event, json.loads(line[len("data: ") :])
            except json.JSONDecodeError:
                continue


def run_agent_round(
    conversation_id: int,
    text: str,
    auto_mode: bool = False,
    image_ids: list[int] | None = None,
) -> str:
    """跑一轮 Agent 循环，把流式事件合并成企业微信可用的单条回复。

    企业微信没有流式渲染，message_delta 全部攒齐再发；ask_user / changes_proposed
    事件转成文字提示（渠道里没有可点选的卡片，全部降级为文本指令交互）。
    auto_mode 由渠道配置决定（企微默认自动模式）：自动模式仍走 PendingChange，
    只是把「人回确认」换成「系统立即接受」，撤销能力保留在网页端。
    """
    parts: list[str] = []
    asks: list[dict] = []
    proposed = 0
    applied = 0
    for frame in agent_stream(
        conversation_id, text, auto_mode=auto_mode, image_ids=image_ids
    ):
        for event, data in _iter_sse(frame):
            if event == "message_delta":
                parts.append(str(data.get("text", "")))
            elif event == "ask_user":
                asks.append(data)
            elif event == "changes_proposed":
                proposed += int(data.get("count", 0))
            elif event == "changes_applied":
                applied += int(data.get("count", 0))
            elif event == "error":
                parts.append(f"\n[出错] {data.get('message', '未知错误')}")
    return assemble_reply("".join(parts).strip(), asks, proposed, applied)


# ---- 指令与会话 ----


def _channel_key(from_user: str) -> str:
    return f"wecom:{from_user}"


def _pending_ids(db, conversation_id: int) -> list[int]:
    rows = (
        db.query(PendingChange.id)
        .filter(
            PendingChange.conversation_id == conversation_id,
            PendingChange.status == "pending",
        )
        .all()
    )
    return [r[0] for r in rows]


def _brief_exc(exc: Exception) -> str:
    """可读错误摘要：只认非空字符串 detail，否则退化为「类型: 消息」并截断。

    与 loop._exc_detail 同样的教训（SQLAlchemy 的 .detail 是 list），但渠道层
    不能反向依赖 agent/，故本地实现。
    """
    detail = getattr(exc, "detail", None)
    if isinstance(detail, str) and detail.strip():
        return detail[:300]
    return f"{type(exc).__name__}: {exc}"[:300]


def handle_command(content: str, from_user: str, channel_key: str | None = None) -> str | None:
    """整条消息精确匹配才算指令（避免「确认一下明天的日程」被误吞）；非指令返回 None。

    channel_key 由渠道适配器指定（自建应用 wecom:<user> / 智能机器人 wecombot:<会话>）。
    """
    if content in _HELP_COMMANDS:
        return _help_text()
    key = channel_key or _channel_key(from_user)
    if content in _NEW_COMMANDS:
        db = session_factory()
        try:
            existed = chat_service.detach_channel_conversation(db, key)
        finally:
            db.close()
        return "已清空上下文，开始新对话。" if existed else "当前没有进行中的会话，直接发消息即可。"
    if content in _ACCEPT_COMMANDS or content in _REJECT_COMMANDS:
        accept = content in _ACCEPT_COMMANDS
        db = session_factory()
        try:
            conv = chat_service.get_by_channel(db, key)
            if conv is None:
                return "当前没有进行中的会话，没有可处理的变更。"
            ids = _pending_ids(db, conv.id)
            if not ids:
                return "当前没有待确认的变更。"
            if accept:
                # 阶段 7 教训：批量接口必须显式传 ids，绝不空参调用
                changes_service.accept_all(db, ids=ids)
                return f"已接受 {len(ids)} 条变更，写入日历/待办。"
            for cid in ids:
                changes_service.reject_change(db, cid)
            return f"已拒绝 {len(ids)} 条变更。"
        except Exception as exc:
            return f"处理失败：{_brief_exc(exc)}"
        finally:
            db.close()
    return None


def dispatch_text(
    from_user: str,
    content: str,
    msg_id: str,
    channel_key: str | None = None,
    image_ids: list[int] | None = None,
) -> str | None:
    """渠道无关的文本消息编排（自建应用 XML 渠道与智能机器人长连接渠道共用）：

    白名单 → MsgId 去重 → 指令（确认/拒绝/新对话/帮助）→ Agent 轮次。
    返回回复文本；返回 None = 被去重/白名单吞掉，调用方应保持沉默。
    传输层（加密 XML / WebSocket 流式帧）由各渠道适配器自己处理。
    """
    s = get_settings()
    allow = {u.strip() for u in s.wecom_allow_users.split(",") if u.strip()}
    if allow and from_user not in allow:
        logger.info("企业微信消息被白名单拦截：from=%s", from_user)
        return None  # 静默忽略，不给非白名单成员任何回复
    if is_duplicate_msg(msg_id):
        return None

    key = channel_key or _channel_key(from_user)
    reply = handle_command(content, from_user, channel_key=key)
    if reply is None:
        # 普通消息 → Agent 轮次（会话按 channel_key 延续，跨重启不丢上下文）
        db = session_factory()
        try:
            conv = chat_service.get_or_create_by_channel(db, key, content)
            conv_id = conv.id
        finally:
            db.close()
        try:
            reply = run_agent_round(
                conv_id, content, auto_mode=s.wecom_auto_mode, image_ids=image_ids
            )
        except Exception as exc:
            logger.exception("企业微信渠道 Agent 轮次失败")
            reply = f"处理异常：{_brief_exc(exc)}"
    return reply


def handle_message(plaintext: str) -> None:
    """自建应用渠道入口：处理一条已解密验签的消息（后台线程执行，绝不向上抛异常）。"""
    try:
        msg = parse_message_xml(plaintext)
    except Exception:
        logger.exception("企业微信消息 XML 解析失败")
        return
    from_user = msg.get("FromUserName", "")
    msg_type = msg.get("MsgType", "")
    if not from_user:
        return
    if msg_type == "event":
        return  # 关注/进入应用等事件推送，无需回复
    if msg_type != "text":
        _safe_send(from_user, "目前只支持文字消息；图片、PDF 等多模态能力请使用网页端。")
        return
    content = (msg.get("Content") or "").strip()
    if not content:
        return
    reply = dispatch_text(from_user, content, msg.get("MsgId", ""))
    if reply is not None:
        _safe_send(from_user, reply)
