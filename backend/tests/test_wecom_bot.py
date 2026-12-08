"""智能机器人长连接渠道测试：帧构造/解析 + 回调编排顺序。

绝不连真实 WebSocket：handle_callback 的 send_fn 用记录器、dispatch 用桩；
共用编排（dispatch_text）的真 Agent 路径沿用假 LLM 客户端验证。
"""
import base64

import pytest
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

import app.agent.loop as loop_module
import app.channels.wecom as wecom
import app.channels.wecom_bot as bot
from app.channels.wecom_crypto import decrypt_media_resource
from app.core.config import get_settings
from app.models import Conversation, Upload
from tests.test_chat_stream import FakeClient, _chunk

PLAIN = [[_chunk(content="机器人回复"), _chunk()]]


@pytest.fixture()
def bot_env(monkeypatch, db_session_factory):
    s = get_settings()
    monkeypatch.setattr(s, "wecom_bot_id", "botid123")
    monkeypatch.setattr(s, "wecom_bot_secret", "bot-secret")
    monkeypatch.setattr(s, "wecom_allow_users", "")
    monkeypatch.setattr(wecom, "session_factory", db_session_factory)
    # Agent 循环自开会话也指内存库（conftest 的 client 夹具不做这件事，本模块测试不用 client）
    monkeypatch.setattr(loop_module, "session_factory", db_session_factory)
    wecom._seen_ids.clear()
    yield
    wecom._seen_ids.clear()


def _msg_frame(content="帮我看下明天安排", *, msgtype="text", chattype="single", req="req-1"):
    body = {
        "msgid": "m-" + req,
        "aibotid": "botid123",
        "chattype": chattype,
        "from": {"userid": "zhangsan"},
        "msgtype": msgtype,
    }
    if chattype == "group":
        body["chatid"] = "chat-9"
    if msgtype == "text":
        body["text"] = {"content": content}
    return {"cmd": "aibot_msg_callback", "headers": {"req_id": req}, "body": body}


# ---- 帧解析 ----


def test_parse_callback_single_and_group():
    info = bot.parse_callback(_msg_frame())
    assert info["userid"] == "zhangsan"
    assert info["channel_key"] == "wecombot:zhangsan"
    assert info["content"] == "帮我看下明天安排"
    grp = bot.parse_callback(_msg_frame(chattype="group"))
    assert grp["channel_key"] == "wecombot:chat-9"  # 群聊按群绑定会话


def test_parse_callback_rejects_non_message_frames():
    assert bot.parse_callback({"cmd": "aibot_event_callback", "headers": {}, "body": {}}) is None
    assert bot.parse_callback({"headers": {"req_id": "x"}, "errcode": 0}) is None  # 应答帧
    bad = _msg_frame()
    bad["body"]["from"] = {}
    assert bot.parse_callback(bad) is None  # 缺 userid


# ---- 帧构造 ----


def test_stream_frame_carries_callback_req_id():
    frame = bot.stream_frame("req-9", "sid", "你好", finish=True)
    assert frame["cmd"] == "aibot_respond_msg"
    assert frame["headers"]["req_id"] == "req-9"  # 官方要求透传回调 req_id
    assert frame["body"] == {
        "msgtype": "stream",
        "stream": {"id": "sid", "finish": True, "content": "你好"},
    }


def test_subscribe_frame_uses_config(bot_env):
    frame = bot.subscribe_frame()
    assert frame["cmd"] == "aibot_subscribe"
    assert frame["body"] == {"bot_id": "botid123", "secret": "bot-secret"}


# ---- 回调编排：流式帧顺序 ----


def test_handle_callback_thinking_then_final(bot_env):
    sent: list[dict] = []
    bot.handle_callback(_msg_frame(req="r1"), sent.append, dispatch_fn=lambda *a, **k: "最终回复")
    assert [f["body"]["stream"]["finish"] for f in sent] == [False, True]
    assert sent[0]["body"]["stream"]["content"] == "思考中…"
    assert sent[1]["body"]["stream"]["content"] == "最终回复"
    # 同一条流式消息：stream.id 一致；req_id 全部透传回调的
    assert len({f["body"]["stream"]["id"] for f in sent}) == 1
    assert all(f["headers"]["req_id"] == "r1" for f in sent)


def _image_frame(req="r-img", *, with_url=True):
    body = {
        "msgid": "m-" + req,
        "from": {"userid": "zhangsan"},
        "msgtype": "image",
        "image": {"url": "https://x/y.enc", "aeskey": "k" * 43} if with_url else {},
    }
    return {"cmd": "aibot_msg_callback", "headers": {"req_id": req}, "body": body}


def test_handle_callback_unsupported_type_gets_hint(bot_env):
    """语音/视频等未支持类型：给提示帧，不进编排。"""
    sent: list[dict] = []
    bot.handle_callback(
        _msg_frame(msgtype="voice", req="r2"), sent.append, dispatch_fn=lambda *a, **k: "x"
    )
    assert len(sent) == 1
    assert sent[0]["body"]["stream"]["finish"] is True
    assert "目前支持文字、图片与 PDF" in sent[0]["body"]["stream"]["content"]


def test_handle_callback_image_without_url_falls_back(bot_env):
    sent: list[dict] = []
    bot.handle_callback(
        _image_frame("r2b", with_url=False), sent.append, dispatch_fn=lambda *a, **k: "x"
    )
    assert "未识别到消息内容" in sent[-1]["body"]["stream"]["content"]


# ---- 多模态：解析 / 解密 / 入库 / 透传 ----


def test_parse_callback_image_and_mixed():
    img = {"url": "https://x/y.enc", "aeskey": "k" * 43}
    info = bot.parse_callback(_image_frame("r-p1"))
    assert info["media"] == [img] and info["content"] == ""

    mixed = {
        "cmd": "aibot_msg_callback",
        "headers": {"req_id": "r-p2"},
        "body": {
            "msgid": "m-p2",
            "from": {"userid": "zhangsan"},
            "msgtype": "mixed",
            "mixed": {
                "msg_item": [
                    {"msgtype": "text", "text": {"content": "这是课表"}},
                    {"msgtype": "image", "image": img},
                ]
            },
        },
    }
    info2 = bot.parse_callback(mixed)
    assert info2["content"] == "这是课表" and info2["media"] == [img]


def test_decrypt_media_resource_roundtrip():
    """官方媒体加密方案回环：AES-256-CBC、IV=钥前16字节、PKCS#7(32)。"""
    key = bytes(range(32))
    aeskey = base64.b64encode(key).decode().rstrip("=")  # 43 位风格
    plain = b"\x89PNG" + b"abc" * 40
    pad = 32 - len(plain) % 32
    enc = Cipher(algorithms.AES(key), modes.CBC(key[:16])).encryptor()
    ct = enc.update(plain + bytes([pad]) * pad) + enc.finalize()
    assert decrypt_media_resource(ct, aeskey) == plain


def test_sniff_content_type():
    assert bot.sniff_content_type(b"\x89PNG\r\n\x1a\n...") == "image/png"
    assert bot.sniff_content_type(b"%PDF-1.7 ...") == "application/pdf"
    assert bot.sniff_content_type(b"RIFF\x00\x00\x00\x00WEBP") == "image/webp"
    assert bot.sniff_content_type(b"ZZZZ") is None


def test_handle_callback_image_saves_and_dispatches(
    bot_env, uploads_tmp, monkeypatch, db_session
):
    """图片帧 → 下载解密(桩) → uploads 白名单入库 → image_ids 进编排 → 流式收尾。"""
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 64
    monkeypatch.setattr(bot, "fetch_media", lambda url, aeskey: png)
    seen: dict = {}

    def dispatch_stub(userid, content, msgid, channel_key=None, image_ids=None):
        seen["image_ids"] = image_ids
        return "识图完成"

    sent: list[dict] = []
    bot.handle_callback(_image_frame("r9"), sent.append, dispatch_fn=dispatch_stub)
    assert seen["image_ids"] and len(seen["image_ids"]) == 1
    upload = db_session.get(Upload, seen["image_ids"][0])
    assert upload.content_type == "image/png"  # 魔数嗅探生效
    assert sent[0]["body"]["stream"]["content"] == "思考中…"
    assert sent[-1]["body"]["stream"]["content"] == "识图完成"
    assert sent[-1]["body"]["stream"]["finish"] is True


def test_handle_callback_bad_media_reports(bot_env, monkeypatch):
    monkeypatch.setattr(bot, "fetch_media", lambda url, aeskey: b"ZZZZ-not-media")
    sent: list[dict] = []
    bot.handle_callback(_image_frame("r10"), sent.append, dispatch_fn=lambda *a, **k: "x")
    assert "图片/PDF 处理失败" in sent[-1]["body"]["stream"]["content"]
    assert sent[-1]["body"]["stream"]["finish"] is True


def test_handle_callback_swallowed_reply_closes_stream(bot_env):
    """dispatch 返回 None（去重/白名单）：流必须以空内容收尾，不能悬挂。"""
    sent: list[dict] = []
    bot.handle_callback(_msg_frame(req="r3"), sent.append, dispatch_fn=lambda *a, **k: None)
    assert sent[-1]["body"]["stream"]["finish"] is True
    assert sent[-1]["body"]["stream"]["content"] == ""


# ---- 与自建应用渠道共用编排 ----


def test_dispatch_binds_bot_channel_key(bot_env, monkeypatch, db_session):
    """机器人渠道走同一 dispatch_text：会话绑定 wecombot: 前缀，跨渠道互不串。"""
    monkeypatch.setattr(loop_module.llm, "get_llm_client", lambda: FakeClient(PLAIN))
    reply = wecom.dispatch_text("zhangsan", "你好", "mid-1", channel_key="wecombot:zhangsan")
    assert reply == "机器人回复"
    conv = db_session.query(Conversation).filter(
        Conversation.channel_key == "wecombot:zhangsan"
    ).one()
    assert len(conv.messages) == 2  # user + assistant


def test_is_configured_follows_env(monkeypatch):
    """显式断言两态：不能依赖本地 .env 有没有填（开发机已配真凭证，裸断言会飘）。"""
    s = get_settings()
    monkeypatch.setattr(s, "wecom_bot_id", "")
    monkeypatch.setattr(s, "wecom_bot_secret", "")
    assert bot.is_configured() is False
    monkeypatch.setattr(s, "wecom_bot_id", "b1")
    monkeypatch.setattr(s, "wecom_bot_secret", "s1")
    assert bot.is_configured() is True
