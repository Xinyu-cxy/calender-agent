"""FastAPI 应用入口。

阶段 0：仅提供健康检查接口，验证服务可运行。
后续阶段将在这里挂载各业务路由（events / todos / categories / chat 等）。
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import get_settings

settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description="AI 智能日程与学习规划助手 - 后端 API",
)

# 开发期允许 Vite 前端（5173 端口）跨域访问；
# 生产环境由 Nginx 同源反向代理，届时应收紧此配置
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health", tags=["system"])
def health_check() -> dict:
    """健康检查：前端与容器编排用它确认后端存活。"""
    return {"status": "ok", "service": "planner-backend", "version": app.version}
