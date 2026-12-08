"""企业微信渠道端到端测试：回调验签 → 后台处理 → Agent/指令 → 主动发消息。

约定（与 Agent 层测试一致）：
- 绝不真实调用 LLM 与企业微信 API：agent 用假客户端剧本（同 test_chat_stream），
  send_text 被 monkeypatch 成记录器；
- wecom.session_factory 替换为内存库 sessionmaker（conftest 已替换 loop 的）。
"""
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import app.agent.loop as loop_module
import app.channels.wecom as wecom
from app.channels.wecom_crypto import WeComCrypto
from app.core.config import get_settings
from app.models import Conversation, Todo
from app.services import changes as changes_service
from app.services import chat as chat_service

TOKEN = "testtoken"
AES_KEY = "abcdefghijklmnopqrstuvwxyz0123456789ABCDEFG"
CORP_ID = "wxcorp123456"

CRYPTO = WeComCrypto(TOKEN, AES_KEY, CORP_ID)


# ---- 假 LLM（剧本化流式 chunk，与 test_chat_stream 同款最小实现）----


def _chunk(content=None, tool_calls=None):
    delta = SimpleNamespace(content=content, tool_calls=tool_calls)
    return SimpleNamespace(choices=[SimpleNamespace(delta=delta, finish_reason=None)])


class _FakeCompletions:
    def __init__(self, scripts):
        self.scripts = scripts
        self.calls = 0

    def create(self, **kwargs):
        script = self.scripts[min(self.calls, len(self.scripts) - 1)]
        self.calls += 1
        return iter(script)


class FakeClient:
    def __init__(self, scripts):
        self.chat = SimpleNamespace(completions=_FakeCompletions(scripts))


PLAIN_REPLY = [[_chunk(content="你好！"), _chunk(content="有什么可以帮你？"), _chunk()]]


# ---- 夹具 ----


@pytest.fixture()
def wecom_env(monkeypatch, db_session_factory):
    """配齐渠道配置 + 会话工厂指内存库 + send_text 变记录器；返回已发送列表。"""
    s = get_settings()
    monkeypatch.setattr(s, "wecom_corp_id", CORP_ID)
    monkeypatch.setattr(s, "wecom_token", TOKEN)
    monkeypatch.setattr(s, "wecom_encoding_aes_key", AES_KEY)
    monkeypatch.setattr(s, "wecom_secret", "test-secret")
    monkeypatch.setattr(s, "wecom_agent_id", 1000002)
    monkeypatch.setattr(s, "wecom_allow_users", "")
    monkeypatch.setattr(wecom, "session_factory", db_session_factory)
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(wecom, "send_text", lambda to, text: sent.append((to, text)))
    return sent


@pytest.fixture(autouse=True)
def _clear_dedup():
    """MsgId 去重表是模块级状态：每个用例前后清空，避免跨用例串扰。"""
    wecom._seen_ids.clear()
    yield
    wecom._seen_ids.clear()


def _post_message(
    client: TestClient,
    content: str,
    *,
    msg_type: str = "text",
    msg_id: str = "1",
    from_user: str = "zhangsan",
):
    """构造一条合法加密的回调 POST（信封 + 签名与生产完全一致）。"""
    xml = (
        f"<xml><ToUserName><![CDATA[{CORP_ID}]]></ToUserName>"
        f"<FromUserName><![CDATA[{from_user}]]></FromUserName>"
        f"<CreateTime>1700000000</CreateTime>"
        f"<MsgType><![CDATA[{msg_type}]]></MsgType>"
        f"<Content><![CDATA[{content}]]></Content>"
        f"<MsgId>{msg_id}</MsgId></xml>"
    )
    enc = CRYPTO.encrypt(xml)
    ts, nonce = "1700000002", "n2"
    body = (
        f"<xml><ToUserName><![CDATA[{CORP_ID}]]></ToUserName>"
        f"<Encrypt><![CDATA[{enc}]]></Encrypt></xml>"
    )
    return client.post(
        "/api/wecom/callback",
        params={"msg_signature": CRYPTO.sign(ts, nonce, enc), "timestamp": ts, "nonce": nonce},
        content=body.encode("utf-8"),
    )


# ---- URL 验证（GET）----


def test_get_url_verification(client: TestClient, wecom_env):
    enc = CRYPTO.encrypt("echo-plain-123")
    ts, nonce = "1700000001", "n1"
    resp = client.get(
        "/api/wecom/callback",
        params={
            "msg_signature": CRYPTO.sign(ts, nonce, enc),
            "timestamp": ts,
            "nonce": nonce,
            "echostr": enc,
        },
    )
    assert resp.status_code == 200
    assert resp.text == "echo-plain-123"  # 明文原样返回


def test_get_url_verification_bad_signature(client: TestClient, wecom_env):
    enc = CRYPTO.encrypt("echo")
    resp = client.get(
        "/api/wecom/callback",
        params={"msg_signature": "bad", "timestamp": "1", "nonce": "n", "echostr": enc},
    )
    assert resp.status_code == 400


def test_callback_404_when_unconfigured(client: TestClient, monkeypatch):
    monkeypatch.setattr(get_settings(), "wecom_corp_id", "")
    resp = client.get(
        "/api/wecom/callback",
        params={"msg_signature": "x", "timestamp": "1", "nonce": "n", "echostr": "y"},
    )
    assert resp.status_code == 404


# ---- 消息驱动 Agent ----


def test_text_message_drives_agent_and_replies(
    client: TestClient, wecom_env, monkeypatch
):
    monkeypatch.setattr(loop_module.llm, "get_llm_client", lambda: FakeClient(PLAIN_REPLY))
    resp = _post_message(client, "你好")
    assert resp.status_code == 200
    assert resp.text == ""  # 立即回空串（不做被动回复）
    assert wecom_env == [("zhangsan", "你好！有什么可以帮你？")]


def test_conversation_persists_across_messages(
    client: TestClient, wecom_env, monkeypatch, db_session
):
    """同一企业微信用户的连续消息进同一会话（channel_key 绑定）。"""
    monkeypatch.setattr(loop_module.llm, "get_llm_client", lambda: FakeClient(PLAIN_REPLY))
    _post_message(client, "第一条", msg_id="a1")
    _post_message(client, "第二条", msg_id="a2")
    convs = db_session.query(Conversation).filter(
        Conversation.channel_key == "wecom:zhangsan"
    ).all()
    assert len(convs) == 1
    assert len(convs[0].messages) == 4  # 2 轮 × (user + assistant)


def test_duplicate_msgid_processed_once(client: TestClient, wecom_env, monkeypatch):
    monkeypatch.setattr(loop_module.llm, "get_llm_client", lambda: FakeClient(PLAIN_REPLY))
    _post_message(client, "你好", msg_id="777")
    _post_message(client, "你好", msg_id="777")  # 企业微信重推
    assert len(wecom_env) == 1


def test_non_text_message_gets_hint(client: TestClient, wecom_env):
    resp = _post_message(client, "", msg_type="image", msg_id="img1")
    assert resp.status_code == 200
    assert "只支持文字消息" in wecom_env[-1][1]


def test_event_message_ignored(client: TestClient, wecom_env):
    resp = _post_message(client, "", msg_type="event", msg_id="ev1")
    assert resp.status_code == 200
    assert wecom_env == []  # 事件推送不回复


def test_allowlist_blocks_other_users(client: TestClient, wecom_env, monkeypatch):
    monkeypatch.setattr(get_settings(), "wecom_allow_users", "lisi")
    monkeypatch.setattr(loop_module.llm, "get_llm_client", lambda: FakeClient(PLAIN_REPLY))
    _post_message(client, "你好", from_user="zhangsan", msg_id="b1")
    assert wecom_env == []  # 非白名单静默忽略
    _post_message(client, "你好", from_user="lisi", msg_id="b2")
    assert len(wecom_env) == 1 and wecom_env[0][0] == "lisi"


# ---- 指令 ----


def test_confirm_command_accepts_pending_changes(
    client: TestClient, wecom_env, db_session
):
    conv = chat_service.get_or_create_by_channel(db_session, "wecom:zhangsan", "早先的对话")
    out = changes_service.propose_todo_changes(
        db_session, [{"operation": "create", "title": "买牛奶"}], conversation_id=conv.id
    )
    assert out["proposed"] == 1

    _post_message(client, "确认", msg_id="c1")
    assert "已接受 1 条变更" in wecom_env[-1][1]
    assert db_session.query(Todo).count() == 1  # 真正写入（同一 PendingChange 通道）


def test_reject_command_discards_pending_changes(
    client: TestClient, wecom_env, db_session
):
    conv = chat_service.get_or_create_by_channel(db_session, "wecom:zhangsan", "早先的对话")
    changes_service.propose_todo_changes(
        db_session, [{"operation": "create", "title": "买牛奶"}], conversation_id=conv.id
    )
    _post_message(client, "拒绝", msg_id="c2")
    assert "已拒绝 1 条变更" in wecom_env[-1][1]
    assert db_session.query(Todo).count() == 0


def test_confirm_without_pending(client: TestClient, wecom_env, db_session):
    chat_service.get_or_create_by_channel(db_session, "wecom:zhangsan", "闲聊")
    _post_message(client, "确认", msg_id="c3")
    assert "没有待确认的变更" in wecom_env[-1][1]


def test_new_conversation_command_detaches(client: TestClient, wecom_env, db_session):
    conv = chat_service.get_or_create_by_channel(db_session, "wecom:zhangsan", "旧上下文")
    _post_message(client, "新对话", msg_id="c4")
    assert "已清空上下文" in wecom_env[-1][1]
    db_session.expire_all()
    assert db_session.get(Conversation, conv.id).channel_key is None
    assert db_session.query(Conversation).count() == 1  # 旧会话保留在历史


def test_help_command(client: TestClient, wecom_env):
    _post_message(client, "帮助", msg_id="c5")
    assert "AI 日程助手" in wecom_env[-1][1]


def test_dispatch_passes_auto_mode_from_setting(client: TestClient, wecom_env, monkeypatch):
    """企微渠道默认自动模式（wecom_auto_mode=true）；开关跟随 env 可关。"""
    calls: list[dict] = []

    def fake_stream(*args, **kwargs):
        calls.append(kwargs)
        return iter([
            'event: conversation\ndata: {"conversation_id": 1}\n\n',
            'event: message_delta\ndata: {"text": "ok"}\n\n',
            'event: done\ndata: {"conversation_id": 1}\n\n',
        ])

    monkeypatch.setattr(wecom, "agent_stream", fake_stream)
    wecom.dispatch_text("zhangsan", "hi", "am-1")
    assert calls[-1]["auto_mode"] is True
    monkeypatch.setattr(get_settings(), "wecom_auto_mode", False)
    wecom.dispatch_text("zhangsan", "hi", "am-2")
    assert calls[-1]["auto_mode"] is False


def test_dispatch_passes_image_ids(client: TestClient, wecom_env, monkeypatch):
    """多模态透传：bot/网页渠道的 image_ids 原样进 agent_stream（analyze_image 链路）。"""
    calls: list[dict] = []

    def fake_stream(*args, **kwargs):
        calls.append(kwargs)
        return iter([
            'event: conversation\ndata: {"conversation_id": 1}\n\n',
            'event: message_delta\ndata: {"text": "ok"}\n\n',
            'event: done\ndata: {"conversation_id": 1}\n\n',
        ])

    monkeypatch.setattr(wecom, "agent_stream", fake_stream)
    wecom.dispatch_text("zhangsan", "看图", "im-1", image_ids=[7])
    assert calls[-1]["image_ids"] == [7]


def test_help_text_follows_auto_mode(client: TestClient, wecom_env, monkeypatch):
    """帮助文案随模式自适应：自动模式不再承诺「回复确认」那套流程。"""
    _post_message(client, "帮助", msg_id="h-1")
    assert "自动生效" in wecom_env[-1][1]
    monkeypatch.setattr(get_settings(), "wecom_auto_mode", False)
    _post_message(client, "帮助", msg_id="h-2")
    assert "回复「确认」" in wecom_env[-1][1]


def test_command_like_sentence_goes_to_agent(client: TestClient, wecom_env, monkeypatch):
    """整句精确匹配才算指令：「确认一下明天的日程」必须进 Agent 而不是触发确认。"""
    monkeypatch.setattr(loop_module.llm, "get_llm_client", lambda: FakeClient(PLAIN_REPLY))
    _post_message(client, "确认一下明天的日程", msg_id="c6")
    assert wecom_env == [("zhangsan", "你好！有什么可以帮你？")]


# ---- 纯函数：回复拼装与分段 ----


def test_run_agent_round_merges_events(monkeypatch):
    """run_agent_round 消费 SSE 事件流：正文合并 + 澄清转编号选项 + 变更确认提示。"""
    frames = [
        'event: conversation\ndata: {"conversation_id": 5}\n\n',
        'event: message_delta\ndata: {"text": "好的，"}\n\n',
        'event: message_delta\ndata: {"text": "已生成提议"}\n\n',
        'event: ask_user\ndata: {"question": "几点开始？", "options": ["9点", "15点"]}\n\n',
        'event: changes_proposed\ndata: {"change_ids": [1, 2], "count": 2}\n\n',
        'event: done\ndata: {"conversation_id": 5}\n\n',
    ]
    monkeypatch.setattr(wecom, "agent_stream", lambda *a, **k: iter(frames))
    reply = wecom.run_agent_round(5, "帮我安排")
    assert reply.startswith("好的，已生成提议")
    assert "几点开始？" in reply and "1. 9点" in reply and "2. 15点" in reply
    assert "已生成 2 条变更提议" in reply and "「确认」" in reply


def test_assemble_reply_empty_fallback():
    assert "没有返回内容" in wecom.assemble_reply("", [], 0, 0)


def test_split_reply_short_text_single_piece():
    assert wecom.split_reply("abc") == ["abc"]


def test_split_reply_long_lines_capped():
    text = "\n".join(f"第{i}行" + "x" * 50 for i in range(60))  # 60 行必然超过 4 段封顶
    pieces = wecom.split_reply(text)
    assert len(pieces) <= wecom._REPLY_MAX_COUNT
    assert all(len(p) <= wecom._REPLY_MAX_CHARS for p in pieces)
    assert pieces[-1].endswith("…")


def test_split_reply_hard_cut_single_long_line():
    pieces = wecom.split_reply("y" * 1500)
    assert all(len(p) <= wecom._REPLY_MAX_CHARS for p in pieces)
    assert "".join(p.rstrip("…") for p in pieces).startswith("y" * 600)
