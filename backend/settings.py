"""环境变量配置。演示项目不写 config.json（Vercel 文件系统只读）。"""

import os
from pathlib import Path

from dotenv import load_dotenv

_PROJECT_ROOT = Path(__file__).resolve().parent.parent

# 配置文件由环境变量决定，优先级：ENV_FILE > APP_ENV > 默认 .env
#   APP_ENV=local（默认） → .env
#   APP_ENV=remote        → .env.remote
#   APP_ENV=production    → .env.production
_ENV_PROFILES = {
    "local": ".env",
    "dev": ".env",
    "development": ".env",
    "remote": ".env.remote",
    "staging": ".env.remote",
    "prod": ".env.production",
    "production": ".env.production",
}

APP_ENV = (os.getenv("APP_ENV") or "local").strip().lower()
_explicit_file = (os.getenv("ENV_FILE") or "").strip()

if _explicit_file:
    # 显式指定文件：找不到要报出来，否则会误以为连的是远程库
    _env_name = _explicit_file
    _strict = True
else:
    # 按档位约定取文件；Vercel 上没有文件是正常的，环境变量直接注入
    _env_name = _ENV_PROFILES.get(APP_ENV, f".env.{APP_ENV}")
    _strict = False

_env_path = Path(_env_name)
if not _env_path.is_absolute():
    _env_path = _PROJECT_ROOT / _env_path

if _env_path.is_file():
    # override=False：进程环境变量优先，便于临时覆盖单个配置
    load_dotenv(_env_path, override=False)
elif _strict:
    print(f"[settings] 警告：ENV_FILE={_env_path} 不存在，仅使用进程环境变量", flush=True)

ENV_FILE = _env_name


def get(name: str, default: str = "") -> str:
    raw = os.getenv(name)
    if raw is None:
        return default
    value = raw.strip()
    # 从 Vercel 面板或 .env 粘贴时容易带上成对引号，导致 URL 解析失败
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        value = value[1:-1].strip()
    return value or default


DATABASE_URL = get("DATABASE_URL")
EMBEDDING_DIM = int(get("EMBEDDING_DIM", "1024"))

CHAT_BASE_URL = get("ARK_CHAT_BASE_URL")
CHAT_API_KEY = get("ARK_CHAT_API_KEY")
CHAT_MODEL = get("ARK_CHAT_MODEL", "auto")

EMBEDDING_BASE_URL = get("ARK_EMBEDDING_BASE_URL")
EMBEDDING_API_KEY = get("ARK_EMBEDDING_API_KEY")
EMBEDDING_MODEL = get("ARK_EMBEDDING_MODEL")
# Voyage / 本地 BGE 支持 query/document 提示；OpenAI 等不认识该字段的服务保持 false
EMBEDDING_USE_INPUT_TYPE = get("EMBEDDING_USE_INPUT_TYPE", "false").lower() in {
    "1", "true", "yes", "on",
}

RERANK_BASE_URL = get("RERANK_BASE_URL")
RERANK_API_KEY = get("RERANK_API_KEY")
RERANK_MODEL = get("RERANK_MODEL")

QUEUE_TOPIC = get("QUEUE_TOPIC", "ingest")
# queue：投递 Vercel Queues（需要 Python 函数消费者）
# inline：请求内直接解析 + 向量化（容器运行时用这个）
INGEST_MODE = get("INGEST_MODE", "queue").lower()

MAX_FILE_BYTES = 4 * 1024 * 1024  # Vercel 请求体上限 4.5MB
