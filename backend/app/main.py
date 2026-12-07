"""FastAPI 应用入口：创建 app、CORS、注册路由、业务异常 -> HTTP 状态码映射。"""
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError

from app.api.routes import categories, changes, chat, events, preferences, todos, uploads
from app.core.config import get_settings
from app.core.exceptions import BadRequestError, ConflictError, NotFoundError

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

app.include_router(categories.router)
app.include_router(events.router)
app.include_router(todos.router)
app.include_router(chat.router)
app.include_router(changes.router)
app.include_router(uploads.router)
app.include_router(preferences.router)


@app.get("/api/health", tags=["system"])
def health_check() -> dict:
    """健康检查：前端与容器编排用它确认后端存活。"""
    return {"status": "ok", "service": "planner-backend", "version": app.version}


# ---- 业务异常统一映射：service 抛异常，这里转成规范的 JSON 错误响应 ----
# Pydantic 校验失败（422）由 FastAPI 自动处理，无需在此定义


@app.exception_handler(NotFoundError)
async def not_found_handler(request: Request, exc: NotFoundError) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": exc.detail})


@app.exception_handler(BadRequestError)
async def bad_request_handler(request: Request, exc: BadRequestError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": exc.detail})


@app.exception_handler(ConflictError)
async def conflict_handler(request: Request, exc: ConflictError) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": exc.detail})


@app.exception_handler(IntegrityError)
async def integrity_error_handler(request: Request, exc: IntegrityError) -> JSONResponse:
    """兜底：外键/唯一约束冲突应在 service 层预检并转为 400/409，
    这里防止漏网的数据库完整性错误变成裸 500（真实事故：category_id=0）。"""
    return JSONResponse(status_code=409, content={"detail": f"数据完整性冲突：{exc.orig}"})
