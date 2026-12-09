"""全局配置。所有可调参数集中在这里，通过 .env 覆盖。"""

import os
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent

# Vercel 的函数文件系统只有 /tmp 可写，且在冷启动之间不保留。
# 本地仍用项目内的 data/，部署时自动切到 /tmp/minirag。
DEFAULT_DATA_DIR = (
    Path(os.getenv("VERCEL_DATA_DIR", "/tmp/minirag"))
    if os.getenv("VERCEL")
    else BASE_DIR / "data"
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"), env_file_encoding="utf-8", extra="ignore"
    )

    app_name: str = "MiniRAG"
    # Vercel 会自动注入 VERCEL=1；也可以用 VERCEL_DATA_DIR 自定义临时目录
    vercel: bool = False
    data_dir: Path = DEFAULT_DATA_DIR
    # 访问后端根路径时跳转到这里；留空则只返回一段说明
    frontend_url: str = "http://127.0.0.1:3000"
    # 直接粘贴标准 DSN 即可，驱动前缀会在 database.py 里自动补全
    database_url: str = "postgresql://rag:ragpass@127.0.0.1:5432/minirag"
    db_pool_size: int = 5
    db_pool_recycle: int = 1800

    # ---- LLM / Embedding（任意 OpenAI 兼容服务：OpenAI / DeepSeek / 通义 / Ollama）----
    api_base: str = "https://api.openai.com/v1"
    api_key: str = ""
    chat_model: str = "gpt-4o-mini"
    embedding_model: str = "text-embedding-3-small"
    request_timeout: float = 120.0

    # 向量服务可以独立配置。留空则复用上面的 api_base / api_key。
    # 典型场景：DeepSeek 做对话（无 embedding 接口）+ 别家做向量。
    embedding_api_base: str = ""
    embedding_api_key: str = ""

    # provider=mock 时无需任何 API Key，用本地哈希向量做演示
    embedding_provider: str = "auto"  # auto | openai | mock
    mock_dim: int = 512

    # 向量列维度。必须与 embedding 模型输出一致，改这一项需要重建 chunks 表
    embedding_dim: int = 512

    # ---- 切分 ----
    chunk_size: int = 500
    chunk_overlap: int = 80
    min_chunk_size: int = 30

    # ---- 检索 ----
    retrieval_mode: str = "hybrid"  # vector | keyword | hybrid
    top_k: int = 5
    recall_k: int = 20  # 融合前的单路召回量
    rrf_k: int = 60
    score_threshold: float = 0.0

    # ---- Rerank（可选二次重排）----
    # 默认关闭：多路召回后用 RRF 已经够用，开启会多一次模型调用。
    # provider=local 时用字符 bigram 重叠度打分，无需 Key。
    rerank_enabled: bool = False
    rerank_provider: str = "openai"  # openai | local
    rerank_model: str = ""
    # 留空则依次回退到 embedding_api_base / api_base，Key 同理
    rerank_api_base: str = ""
    rerank_api_key: str = ""

    # ---- 生成 ----
    max_context_chunks: int = 5
    temperature: float = 0.3
    max_tokens: int = 1500


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.data_dir.mkdir(parents=True, exist_ok=True)
    return s


settings = get_settings()
