"""全局配置（12-Factor 规范：配置与代码分离）。

所有配置项都可以通过环境变量或 backend/.env 文件覆盖：
环境变量名 = 字段名大写，例如 database_url -> DATABASE_URL。
"""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",  # 相对「启动 uvicorn 时所在目录」，即 backend/
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ---- 应用 ----
    app_name: str = "AI 智能日程与学习规划助手"
    debug: bool = True
    cors_origins: list[str] = ["http://localhost:5173"]

    # ---- 数据库 ----
    # SQLite 相对路径以「启动 uvicorn 时所在目录」为基准；
    # Docker 容器内由环境变量覆盖为绝对路径 sqlite:////app/data/planner.db
    database_url: str = "sqlite:///./data/planner.db"

    # ---- 文件上传（图片）----
    # 相对路径同样以启动目录为基准；Docker 内覆盖为 /app/data/uploads（挂在数据卷里）
    uploads_dir: str = "./data/uploads"

    # ---- LLM（通义千问 · 阿里云百炼 DashScope OpenAI 兼容接口）----
    # API Key 在 https://bailian.console.aliyun.com/ 创建，写入 .env，绝不提交到 git
    llm_api_key: str = ""
    llm_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    llm_model: str = "qwen-plus"  # 文本理解 / 工具调用主力模型
    llm_vision_model: str = "qwen-vl-plus"  # 截图识别用视觉模型（阶段 6 使用）

    # ---- 企业微信渠道（阶段 9）----
    # 自建应用凭证：企业微信管理后台 →「应用管理」→ 自建应用（AgentId/Secret），
    # CorpID 在「我的企业」页；Token/EncodingAESKey 在应用「接收消息」设置里生成。
    # corp_id/token/aes_key 任一缺失 = 渠道未启用（/api/wecom/callback 返回 404）。
    # 全部是敏感信息，写 .env，绝不提交 git。
    wecom_corp_id: str = ""
    wecom_agent_id: int = 0
    wecom_secret: str = ""
    wecom_token: str = ""
    wecom_encoding_aes_key: str = ""
    # 允许使用的成员白名单（逗号分隔的企业微信账号）；留空 = 企业内全员可用
    wecom_allow_users: str = ""
    # 智能机器人长连接渠道（阶段 9 v2）：管理后台创建 API 模式机器人并选「长连接」后
    # 在机器人 API 设置里获取 BotID 与长连接专用 Secret；两者齐全即自动启用长连接客户端。
    # 该渠道不需要公网域名/备案（本机主动出站 WebSocket），与自建应用回调渠道可并存。
    wecom_bot_id: str = ""
    wecom_bot_secret: str = ""
    # 企微渠道对话默认自动模式（用户 2026-12-08 指定）：提议后立即由系统接受，
    # 仍走 PendingChange 通道（保审计与撤销，网页端「最近已应用」可撤销）
    wecom_auto_mode: bool = True
    # 企业微信 API 根地址（一般不改；单测/代理场景可覆盖）
    wecom_api_base: str = "https://qyapi.weixin.qq.com"


@lru_cache
def get_settings() -> Settings:
    """带缓存的配置读取：整个进程生命周期只解析一次 .env。"""
    return Settings()
