"""业务异常：service 层抛出，main.py 统一映射为 HTTP 状态码。

这样分层的好处：service 层是纯 Python（不 import FastAPI），可独立单测；
路由层也不需要写一堆 try/except，异常自动变成规范的 JSON 错误响应。
"""


class AppError(Exception):
    """所有业务异常的基类。detail 会原样返回给前端。"""

    def __init__(self, detail: str) -> None:
        self.detail = detail
        super().__init__(detail)


class NotFoundError(AppError):
    """资源不存在 -> HTTP 404"""

    def __init__(self, detail: str = "资源不存在") -> None:
        super().__init__(detail)


class BadRequestError(AppError):
    """请求违反业务规则（如结束时间早于开始时间）-> HTTP 400"""

    def __init__(self, detail: str = "请求不合法") -> None:
        super().__init__(detail)


class ConflictError(AppError):
    """资源冲突（如分类重名）-> HTTP 409"""

    def __init__(self, detail: str = "资源冲突") -> None:
        super().__init__(detail)
