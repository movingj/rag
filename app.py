"""Vercel 函数入口（框架预设模式）。

Vercel 的 Python 运行时会在项目根目录寻找 ``app.py`` / ``index.py`` / ``main.py``
等入口文件，并加载其中名为 ``app`` 的 ASGI 对象。本项目真正的应用在
``backend/app/main.py``，这里只做两件事：

1. 把仓库根目录加入 ``sys.path``，使 ``backend.app.main`` 可被导入；
2. 挂一个中间件剥掉前端统一使用的 ``/api`` 前缀。

关于第 2 点：前端所有请求都发往 ``/api/xxx``（本地由 Vite 代理 rewrite 掉
``/api``），而 FastAPI 里注册的是 ``/xxx``。部署到 Vercel 后请求路径会原样
透传给应用，因此在这里统一归一化，前后端代码都不必改动。
"""

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from starlette.middleware.base import BaseHTTPMiddleware  # noqa: E402

from backend.app.main import app  # noqa: E402


def _normalize(path: str) -> str:
    """把带 /api 前缀的路径还原成 FastAPI 注册的路径。"""
    if path in ("", "/", "/api", "/api/", "/api/index", "/api/index/"):
        return "/"
    if path.startswith("/api/"):
        return path[4:]
    return path


class StripApiPrefixMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        path = request.scope.get("path", "/")
        normalized = _normalize(path)
        if normalized != path:
            request.scope["path"] = normalized
            request.scope["raw_path"] = normalized.encode("utf-8")
        return await call_next(request)


app.add_middleware(StripApiPrefixMiddleware)
