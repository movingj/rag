"""统一处理前端的 ``/api`` 前缀。

前端所有请求都发往 ``/api/xxx``（本地由 Vite 代理 rewrite 掉 ``/api``），而
FastAPI 里注册的是 ``/xxx``。Vercel 会把请求路径原样透传给应用，因此在入口处
做一次归一化，前后端代码都不必为部署环境改写。

放在这里而不是入口文件里，是为了让「仓库根目录」与「backend 目录」两种
Vercel Root Directory 配置共用同一份逻辑，避免两处实现漂移。
"""

from starlette.middleware.base import BaseHTTPMiddleware

# 需要映射成根路径的几种形态（重写后可能是 /api/index，也可能是裸 /api）
_ROOT_PATHS = frozenset(
    {"", "/", "/api", "/api/", "/api/index", "/api/index/", "/index", "/index/"}
)


def normalize_path(path: str) -> str:
    if path in _ROOT_PATHS:
        return "/"
    if path.startswith("/api/"):
        return path[4:]
    return path


class StripApiPrefixMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        path = request.scope.get("path", "/")
        normalized = normalize_path(path)
        if normalized != path:
            request.scope["path"] = normalized
            request.scope["raw_path"] = normalized.encode("utf-8")
        return await call_next(request)


def install(app) -> None:
    """给 FastAPI 实例挂上该中间件。"""
    app.add_middleware(StripApiPrefixMiddleware)
