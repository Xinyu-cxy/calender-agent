"""企业微信回调路由（阶段 9）：URL 验证（GET）+ 消息接收（POST）。

路由只做参数解析与响应组装（分层铁律）：验签/解密在 channels/wecom_crypto，
消息编排在 channels/wecom。企业微信要求 5 秒内响应否则重推同一消息——
所以这里验签解密后**立即回 200 空串**（不做被动回复），处理放 BackgroundTasks
（Starlette 在响应发出后执行，同步函数自动进线程池，Agent 循环是同步风格）。
"""
import logging

from fastapi import APIRouter, BackgroundTasks, Request
from fastapi.responses import PlainTextResponse

from app.channels import wecom as wecom_channel
from app.channels.wecom_crypto import extract_encrypt
from app.core.exceptions import AppError, NotFoundError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/wecom", tags=["wecom"])


def _require_configured() -> None:
    if not wecom_channel.is_configured():
        raise NotFoundError("企业微信渠道未配置")


@router.get("/callback")
def verify_url(
    msg_signature: str, timestamp: str, nonce: str, echostr: str
) -> PlainTextResponse:
    """企业微信保存回调配置时的 URL 验证：验签解密 echostr，明文原样返回。"""
    _require_configured()
    try:
        plaintext = wecom_channel.get_crypto().verify_and_decrypt(
            msg_signature, timestamp, nonce, echostr
        )
    except AppError as exc:
        # 失败原因必须进服务端日志：企微后台只显示「验证失败」，400 响应体没人看得到
        # （真实排查案例：Token/AESKey 都对、仅 CorpID 抄错 → receiveid 不一致）
        logger.warning("企业微信 URL 验证失败：%s", exc.detail)
        raise
    return PlainTextResponse(plaintext)


@router.post("/callback")
async def receive_message(
    request: Request,
    background: BackgroundTasks,
    msg_signature: str,
    timestamp: str,
    nonce: str,
) -> PlainTextResponse:
    """接收加密消息：验签解密 → 丢后台处理 → 立即回空串（主动发消息走 message/send）。"""
    _require_configured()
    body = await request.body()
    try:
        encrypt = extract_encrypt(body)
        plaintext = wecom_channel.get_crypto().verify_and_decrypt(
            msg_signature, timestamp, nonce, encrypt
        )
    except AppError as exc:
        # 附 body 前 200 字节：公网地址会被爬虫探测（非 XML body），
        # 有这段日志才能一眼区分「爬虫噪声」和「真推送但解密失败」
        logger.warning("企业微信消息验签/解密失败：%s | body 前缀: %r", exc.detail, body[:200])
        raise
    background.add_task(wecom_channel.handle_message, plaintext)
    return PlainTextResponse("")
