"""企业微信回调消息的签名与加解密（官方加密方案，纯函数无 I/O，可独立单测）。

方案要点（企业微信「加解密方案说明」）：
- EncodingAESKey 为 43 位 base64 串，补「=」解码得 32 字节 AES 密钥，IV = 密钥前 16 字节；
- 明文布局 = random(16) + msg_len(4 字节网络序) + msg + receive_id(即 CorpID)；
- 密文 = AES-256-CBC(PKCS#7(明文布局)) 再 base64；
- 签名 msg_signature = SHA1( [token, timestamp, nonce, encrypt] 四串字典序排序后拼接 )；
- URL 验证（GET）：验签解密 echostr 后**原样返回明文**；
- 收消息（POST）：解密 XML 信封里的 <Encrypt> 节点得到消息 XML。

安全注记：ElementTree 默认不解析外部实体（无 XXE 风险）；信封解析发生在验签
之前是官方方案的固有顺序（微信官方 SDK 亦如此），解密与验签失败一律抛
BadRequestError（路由层统一映射 400），不回显任何内部细节。
"""
import base64
import binascii
import hashlib
import hmac
import os
import struct
import xml.etree.ElementTree as ET

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from app.core.exceptions import BadRequestError

_BLOCK = 32  # 官方方案 PKCS#7 以 32 字节为块


def _pkcs7_pad(data: bytes) -> bytes:
    amount = _BLOCK - len(data) % _BLOCK
    return data + bytes([amount]) * amount


def _pkcs7_unpad(data: bytes) -> bytes:
    if not data:
        raise BadRequestError("密文内容为空")
    amount = data[-1]
    if amount < 1 or amount > _BLOCK or amount > len(data):
        raise BadRequestError("密文格式错误（PKCS#7 填充非法）")
    return data[:-amount]


class WeComCrypto:
    """绑定一组 (token, encoding_aes_key, corp_id) 的验签 + 加解密器。"""

    def __init__(self, token: str, encoding_aes_key: str, corp_id: str):
        if len(encoding_aes_key) != 43:
            raise BadRequestError("EncodingAESKey 必须为 43 位")
        try:
            self.key = base64.b64decode(encoding_aes_key + "=")
        except binascii.Error as exc:
            raise BadRequestError("EncodingAESKey 不是合法的 base64") from exc
        if len(self.key) != 32:
            raise BadRequestError("EncodingAESKey 解码后长度必须为 32 字节")
        self.token = token
        self.corp_id = corp_id

    # ---- 签名 ----

    def sign(self, timestamp: str, nonce: str, encrypt: str) -> str:
        """msg_signature：四个字符串字典序排序后拼接再 SHA1（官方定义）。"""
        parts = sorted([self.token, timestamp, nonce, encrypt])
        return hashlib.sha1("".join(parts).encode("utf-8")).hexdigest()

    # ---- 加解密 ----

    def encrypt(self, plaintext: str) -> str:
        """明文 → base64 密文（回复被动消息 / 测试构造 echostr 用）。"""
        msg = plaintext.encode("utf-8")
        buf = (
            os.urandom(16)
            + struct.pack(">I", len(msg))
            + msg
            + self.corp_id.encode("utf-8")
        )
        encryptor = Cipher(algorithms.AES(self.key), modes.CBC(self.key[:16])).encryptor()
        return base64.b64encode(encryptor.update(_pkcs7_pad(buf)) + encryptor.finalize()).decode()

    def decrypt(self, ciphertext_b64: str) -> str:
        """base64 密文 → 明文；校验 receive_id 与 CorpID 一致（防串企业）。"""
        try:
            raw = base64.b64decode(ciphertext_b64)
        except binascii.Error as exc:
            raise BadRequestError("密文不是合法的 base64") from exc
        decryptor = Cipher(algorithms.AES(self.key), modes.CBC(self.key[:16])).decryptor()
        try:
            buf = _pkcs7_unpad(decryptor.update(raw) + decryptor.finalize())
        except BadRequestError:
            raise
        except Exception as exc:
            raise BadRequestError("AES 解密失败") from exc
        if len(buf) < 20:
            raise BadRequestError("解密内容长度非法")
        msg_len = struct.unpack(">I", buf[16:20])[0]
        if 20 + msg_len > len(buf):
            raise BadRequestError("解密内容长度字段非法")
        msg, receive_id = buf[20 : 20 + msg_len], buf[20 + msg_len :]
        rid = receive_id.decode("utf-8", errors="replace")
        # 真实观测（2026-12-08）：部分企业（如新注册/未认证）的回调密文 receiveid
        # 为空串，而官方规范声称应等于 CorpID——故空值放行，非空且不匹配才拒绝（防串企业）。
        # 安全性不受影响：验签通过(Token) + 解密成功(AESKey) 已证明发送方持有本应用密钥，
        # receiveid 只是附加的归属校验。
        if rid and rid != self.corp_id:
            raise BadRequestError("receiveid 与 CorpID 不一致")
        return msg.decode("utf-8")

    def verify_and_decrypt(
        self, msg_signature: str, timestamp: str, nonce: str, encrypt: str
    ) -> str:
        """验签（常量时间比较，防时序侧信道）通过后解密。"""
        expected = self.sign(timestamp, nonce, encrypt)
        if not hmac.compare_digest(expected, msg_signature or ""):
            raise BadRequestError("签名验证失败")
        return self.decrypt(encrypt)


def decrypt_media_resource(data: bytes, aeskey: str) -> bytes:
    """智能机器人长连接的多媒体资源解密（官方方案，与消息加解密不同）：

    AES-256-CBC、IV = aeskey 前 16 字节、PKCS#7 填充至 32 字节倍数；
    每个下载链接的 aeskey 唯一（base64，43 位同 EncodingAESKey 风格）。
    """
    try:
        key = base64.b64decode(aeskey + "=") if len(aeskey) == 43 else base64.b64decode(aeskey)
    except binascii.Error as exc:
        raise BadRequestError("媒体 aeskey 不是合法的 base64") from exc
    if len(key) != 32:
        raise BadRequestError("媒体 aeskey 解码后长度必须为 32 字节")
    decryptor = Cipher(algorithms.AES(key), modes.CBC(key[:16])).decryptor()
    return _pkcs7_unpad(decryptor.update(data) + decryptor.finalize())


# ---- XML 辅助 ----


def extract_encrypt(xml_body: bytes) -> str:
    """从回调 XML 信封中提取 <Encrypt> 节点文本。"""
    try:
        root = ET.fromstring(xml_body)
    except ET.ParseError as exc:
        raise BadRequestError("请求体不是合法的 XML") from exc
    node = root.find("Encrypt")
    if node is None or not (node.text or "").strip():
        raise BadRequestError("请求体缺少 Encrypt 节点")
    return node.text.strip()


def parse_message_xml(plaintext: str) -> dict[str, str]:
    """把解密后的消息 XML 转成扁平字典（值一律去首尾空白）。"""
    try:
        root = ET.fromstring(plaintext)
    except ET.ParseError as exc:
        raise BadRequestError("消息 XML 格式非法") from exc
    return {child.tag: (child.text or "").strip() for child in root}
