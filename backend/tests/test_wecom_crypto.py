"""企业微信加解密纯函数测试：签名规则、加解密回环、receiveid 校验、XML 辅助。

不依赖网络与真实凭证——加密方案是对称的确定性算法，自造密钥即可完整覆盖。
"""
import hashlib

import pytest

from app.channels.wecom_crypto import (
    WeComCrypto,
    extract_encrypt,
    parse_message_xml,
)
from app.core.exceptions import BadRequestError

TOKEN = "testtoken"
# 官方规定的 43 位字符集样例（base64 可解码为 32 字节）
AES_KEY = "abcdefghijklmnopqrstuvwxyz0123456789ABCDEFG"
CORP_ID = "wxcorp123456"


@pytest.fixture()
def crypto() -> WeComCrypto:
    return WeComCrypto(TOKEN, AES_KEY, CORP_ID)


def test_sign_is_sorted_sha1(crypto):
    """签名 = SHA1(sort(token, timestamp, nonce, encrypt) 拼接)——独立实现钉死排序规则。"""
    ts, nonce, enc = "1700000000", "nonce1", "ENCRYPTED"
    expected = hashlib.sha1(
        "".join(sorted([TOKEN, ts, nonce, enc])).encode("utf-8")
    ).hexdigest()
    assert crypto.sign(ts, nonce, enc) == expected


def test_encrypt_decrypt_roundtrip(crypto):
    plaintext = "<xml><Content>你好，企业微信</Content></xml>"
    ciphertext = crypto.encrypt(plaintext)
    assert crypto.decrypt(ciphertext) == plaintext


def test_encrypt_uses_random_prefix(crypto):
    """明文布局含 16 字节随机前缀：同一明文两次加密结果必须不同。"""
    assert crypto.encrypt("same") != crypto.encrypt("same")


def test_verify_and_decrypt_ok(crypto):
    enc = crypto.encrypt("hello")
    ts, nonce = "1700000001", "n1"
    sig = crypto.sign(ts, nonce, enc)
    assert crypto.verify_and_decrypt(sig, ts, nonce, enc) == "hello"


def test_verify_rejects_bad_signature(crypto):
    enc = crypto.encrypt("hello")
    with pytest.raises(BadRequestError, match="签名"):
        crypto.verify_and_decrypt("deadbeef", "1700000001", "n1", enc)


def test_decrypt_rejects_other_corp_id(crypto):
    """同密钥但 receiveid 不同（串企业）必须拒绝。"""
    other = WeComCrypto(TOKEN, AES_KEY, "anothercorp")
    with pytest.raises(BadRequestError, match="receiveid"):
        other.decrypt(crypto.encrypt("hello"))


def test_decrypt_accepts_empty_receiveid():
    """部分企业（新注册/未认证）回调密文 receiveid 为空串（2026-12-08 真实案例）：放行。"""
    empty_rid = WeComCrypto(TOKEN, AES_KEY, "")  # 加密时嵌入空 receiveid
    ct = empty_rid.encrypt("hello")
    assert WeComCrypto(TOKEN, AES_KEY, CORP_ID).decrypt(ct) == "hello"


def test_decrypt_rejects_tampered_ciphertext(crypto):
    import base64

    raw = bytearray(base64.b64decode(crypto.encrypt("hello")))
    raw[20] ^= 0xFF  # 翻转密文中间一个比特
    with pytest.raises(BadRequestError):
        crypto.decrypt(base64.b64encode(bytes(raw)).decode())


@pytest.mark.parametrize("bad_key", ["tooshort", "a" * 43 + "x", "!" * 43])
def test_invalid_encoding_aes_key_rejected(bad_key):
    with pytest.raises(BadRequestError):
        WeComCrypto(TOKEN, bad_key, CORP_ID)


def test_extract_encrypt_from_envelope():
    body = (
        b"<xml><ToUserName><![CDATA[corp]]></ToUserName>"
        b"<Encrypt><![CDATA[abc123]]></Encrypt><AgentID>1000002</AgentID></xml>"
    )
    assert extract_encrypt(body) == "abc123"


def test_extract_encrypt_missing_node():
    with pytest.raises(BadRequestError, match="Encrypt"):
        extract_encrypt(b"<xml><ToUserName>corp</ToUserName></xml>")


def test_parse_message_xml_flattens_cdata():
    msg = parse_message_xml(
        "<xml><ToUserName><![CDATA[corp]]></ToUserName>"
        "<FromUserName><![CDATA[zhangsan]]></FromUserName>"
        "<CreateTime>1700000000</CreateTime>"
        "<MsgType><![CDATA[text]]></MsgType>"
        "<Content><![CDATA[ 明天开会 ]]></Content>"
        "<MsgId>123456</MsgId></xml>"
    )
    assert msg["MsgType"] == "text"
    assert msg["Content"] == "明天开会"  # 首尾空白已去除
    assert msg["FromUserName"] == "zhangsan"
    assert msg["MsgId"] == "123456"
