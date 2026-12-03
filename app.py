"""Vercel 函数入口——Root Directory = 仓库根目录时使用。

Vercel 的 Python 运行时会在项目根目录寻找 ``app.py`` / ``index.py`` / ``main.py``
等入口文件，并加载其中名为 ``app`` 的 ASGI 对象。真正的应用在
``backend/app/main.py``，这里只负责把它接出来并统一处理 ``/api`` 前缀。

若 Vercel 项目的 Root Directory 设成了 ``backend``，实际生效的是
``backend/index.py``，两者行为完全一致（共用 backend/app/api_prefix.py）。
"""

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from backend.app.api_prefix import install  # noqa: E402
from backend.app.main import app  # noqa: E402

install(app)
