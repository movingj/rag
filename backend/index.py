"""Vercel 函数入口——Root Directory = ``backend`` 时使用。

Vercel 会依次在项目根目录寻找 ``app.py`` / ``index.py`` / ``server.py`` /
``main.py`` / ``wsgi.py`` / ``asgi.py``。这里用 ``index.py`` 而不是 ``app.py``，
是为了避免与同目录下的 ``app/`` 包同名冲突。

行为与仓库根目录的 ``app.py`` 完全一致：导出 ``app`` 并挂上 ``/api`` 前缀归一化。
"""

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from app.api_prefix import install  # noqa: E402
from app.main import app  # noqa: E402

install(app)
