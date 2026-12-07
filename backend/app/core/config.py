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


@lru_cache
def get_settings() -> Settings:
    """带缓存的配置读取：整个进程生命周期只解析一次 .env。"""
    return Settings()
