"""LLM 接入层：全项目唯一允许出现 LLM SDK 的文件（架构铁律 4）。

当前供应商：通义千问（阿里云百炼 DashScope 的 OpenAI 兼容接口）。
openai SDK + 自定义 base_url 即可接入；模型名/密钥全部 env 驱动。
未来更换供应商：OpenAI 兼容服务只改 env；不兼容的重写本文件，
业务代码（loop/tools/prompts）不需要动。
"""
from functools import lru_cache

from openai import OpenAI

from app.core.config import get_settings


class LLMNotConfiguredError(RuntimeError):
    """LLM_API_KEY 未配置。Agent 循环捕获后转成友好的 SSE error 事件，
    而不是让接口 500——日历的手动功能不依赖 LLM，AI 挂了产品仍可用。"""


@lru_cache
def get_llm_client() -> OpenAI:
    settings = get_settings()
    key = settings.llm_api_key
    # 空值或 .env.example 里的占位符都视为未配置
    if not key or key.startswith("sk-xxxx"):
        raise LLMNotConfiguredError(
            "LLM API Key 未配置：请在阿里云百炼控制台（bailian.console.aliyun.com）"
            "创建 API Key，填入 backend/.env 的 LLM_API_KEY 后重启后端"
        )
    return OpenAI(api_key=key, base_url=settings.llm_base_url)


def get_model() -> str:
    return get_settings().llm_model


def call_vision(image_base64: str, media_type: str, prompt: str) -> str:
    """调用视觉模型（qwen-vl 系列）分析一张图片，返回模型的文本输出。

    与文本模型共用同一个客户端（DashScope 兼容端点），仅模型名不同
    （LLM_VISION_MODEL）。图片以 base64 data URL 形式随消息发送，
    这是 OpenAI 兼容接口的标准视觉输入格式。
    """
    client = get_llm_client()
    resp = client.chat.completions.create(
        model=get_settings().llm_vision_model,
        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{media_type};base64,{image_base64}"},
                    },
                    {"type": "text", "text": prompt},
                ],
            }
        ],
        max_tokens=4096,
    )
    return resp.choices[0].message.content or ""
