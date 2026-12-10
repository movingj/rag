"""全局配置。所有可调参数集中在这里，通过环境变量或 .env 覆盖。

优先级（从高到低）：
    1. 进程环境变量（Vercel / Docker / shell 里 export 的）
    2. .env 文件
    3. 代码里的默认值

pydantic-settings 默认就是这个顺序，但有两处容易踩坑，这里显式兜住：

* **值带引号**：Vercel 或某些面板里填 `DATABASE_URL="postgresql://..."`，
  引号会被原样带进值里，导致 DSN 解析失败、连接打到一个叫 `"postgresql` 的
  主机上。用 NoDecode + 自定义解析器把首尾引号剥掉。
* **值带空白/换行**：从终端粘贴时常见，同样在解析器里 strip。
"""

import os
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent

# Vercel 的函数文件系统只有 /tmp 可写，且在冷启动之间不保留。
# 本地仍用项目内的 data/，部署时自动切到 /tmp/minirag。
DEFAULT_DATA_DIR = (
    Path(os.getenv("VERCEL_DATA_DIR", "/tmp/minirag"))
    if os.getenv("VERCEL")
    else BASE_DIR / "data"
)


def _clean(value: Any) -> Any:
    """去掉首尾空白和成对引号。非字符串原样返回。"""
    if not isinstance(value, str):
        return value
    text = value.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in ("'", '"'):
        text = text[1:-1].strip()
    return text


# 需要剥引号的字符串字段。主要就是 DSN 和各类 Key / 地址。
CleanStr = Annotated[str, NoDecode]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        # 变量名大小写不敏感：database_url <- DATABASE_URL / Database_Url 都行
        case_sensitive=False,
    )

    app_name: str = "MiniRAG"
    # Vercel 会自动注入 VERCEL=1；也可以用 VERCEL_DATA_DIR 自定义临时目录
    vercel: bool = False
    data_dir: Path = DEFAULT_DATA_DIR
    # 访问后端根路径时跳转到这里；留空则只返回一段说明
    frontend_url: str = "http://127.0.0.1:3000"
    # 直接粘贴标准 DSN 即可，驱动前缀会在 database.py 里自动补全
    database_url: CleanStr = "postgresql://rag:ragpass@127.0.0.1:5432/minirag"
    db_pool_size: int = 5
    db_pool_recycle: int = 1800

    # ---- LLM / Embedding（任意 OpenAI 兼容服务：OpenAI / DeepSeek / 通义 / Ollama）----
    api_base: CleanStr = "https://api.openai.com/v1"
    api_key: CleanStr = ""
    chat_model: str = "gpt-4o-mini"
    embedding_model: str = "text-embedding-3-small"
    request_timeout: float = 120.0

    # 向量服务可以独立配置。留空则复用上面的 api_base / api_key。
    # 典型场景：DeepSeek 做对话（无 embedding 接口）+ 别家做向量。
    embedding_api_base: CleanStr = ""
    embedding_api_key: CleanStr = ""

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
    rerank_api_base: CleanStr = ""
    rerank_api_key: CleanStr = ""

    # ---- 生成 ----
    max_context_chunks: int = 5
    temperature: float = 0.3
    max_tokens: int = 1500

    @field_validator(
        "database_url",
        "api_base",
        "api_key",
        "embedding_api_base",
        "embedding_api_key",
        "rerank_api_base",
        "rerank_api_key",
        "frontend_url",
        "chat_model",
        "embedding_model",
        "embedding_provider",
        "retrieval_mode",
        "rerank_provider",
        "rerank_model",
        mode="before",
    )
    @classmethod
    def _strip(cls, v: Any) -> Any:
        return _clean(v)

    @field_validator("vercel", mode="before")
    @classmethod
    def _vercel_flag(cls, v: Any) -> Any:
        """VERCEL 在 Vercel 上是字符串 "1"，在 .env 里可能是 "true"。

        bool 类型本身能处理这些，但空字符串会报错，这里兜一下。
        """
        if isinstance(v, str):
            text = v.strip().lower()
            if text == "":
                return False
            return text not in ("0", "false", "no", "off")
        return v

    @property
    def db_url_masked(self) -> str:
        """脱敏后的 DSN，可安全打印到日志。"""
        from sqlalchemy.engine import make_url

        try:
            return make_url(self.database_url).render_as_string(hide_password=True)
        except Exception:  # noqa: BLE001
            return "<无法解析>"


def _describe_source(key: str) -> str:
    """这个配置值是从哪来的：环境变量 / .env / 默认值。"""
    if os.getenv(key) not in (None, ""):
        return "env"
    if os.getenv(key.upper()) not in (None, ""):
        return "env"
    env_file = BASE_DIR / ".env"
    if env_file.exists():
        try:
            for line in env_file.read_text(encoding="utf-8").splitlines():
                stripped = line.strip()
                if not stripped or stripped.startswith("#") or "=" not in stripped:
                    continue
                name = stripped.split("=", 1)[0].strip()
                if name.lower() == key.lower():
                    return ".env"
        except OSError:
            pass
    return "default"


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.data_dir.mkdir(parents=True, exist_ok=True)
    return s


settings = get_settings()


def describe_db_source() -> str:
    return _describe_source("database_url")
