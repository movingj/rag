"""Embedding 服务。

支持两种 provider：
- openai: 任意 OpenAI 兼容的 /embeddings 接口（OpenAI / DeepSeek / 通义 / Ollama / vLLM）
- mock:   本地哈希向量，无需任何 Key，用于开箱即用的演示与自测

对外统一返回 L2 归一化后的 float32 矩阵，检索时用内积即余弦相似度。
"""

from __future__ import annotations

import asyncio
import hashlib
import math

import httpx
import numpy as np

from app.config import settings
from app.services.tokenizer import tokenize


class EmbeddingError(RuntimeError):
    pass


def _normalize_rows(mat: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(mat, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return (mat / norms).astype(np.float32)


class MockEmbedder:
    """Hashing trick + TF 权重。零依赖，纯 CPU，速度极快。

    局限：不具备真正的语义泛化能力，只做词面相似。适合演示和单元测试。
    """

    def __init__(self, dim: int) -> None:
        self.dim = dim

    def _embed_one(self, text: str) -> np.ndarray:
        vec = np.zeros(self.dim, dtype=np.float32)
        tokens = tokenize(text)
        if not tokens:
            return vec
        counts: dict[str, int] = {}
        for t in tokens:
            counts[t] = counts.get(t, 0) + 1
        for tok, tf in counts.items():
            digest = hashlib.md5(tok.encode("utf-8")).digest()
            idx = int.from_bytes(digest[:4], "little") % self.dim
            sign = 1.0 if digest[4] & 1 else -1.0
            vec[idx] += sign * (1.0 + math.log(tf))
        return vec

    async def embed(self, texts: list[str]) -> np.ndarray:
        mat = np.vstack([self._embed_one(t) for t in texts]) if texts else np.zeros(
            (0, self.dim), dtype=np.float32
        )
        return _normalize_rows(mat)

    @property
    def name(self) -> str:
        return f"mock-hash-{self.dim}"


class OpenAIEmbedder:
    def __init__(self, base: str, key: str, model: str, timeout: float) -> None:
        self.url = base.rstrip("/") + "/embeddings"
        self.key = key
        self.model = model
        self.timeout = timeout
        self._client: httpx.AsyncClient | None = None
        self._dim: int | None = None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=self.timeout,
                headers={"Authorization": f"Bearer {self.key}"},
            )
        return self._client

    async def embed(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self._dim or 1), dtype=np.float32)
        client = await self._get_client()
        vectors: list[list[float]] = []
        # 分批，避免单次请求过大
        for i in range(0, len(texts), 64):
            batch = [t[:8000] for t in texts[i : i + 64]]
            try:
                resp = await client.post(
                    self.url, json={"model": self.model, "input": batch}
                )
                resp.raise_for_status()
            except httpx.HTTPStatusError as e:
                raise EmbeddingError(
                    f"Embedding 接口返回 {e.response.status_code}: {e.response.text[:300]}"
                ) from e
            except httpx.HTTPError as e:
                raise EmbeddingError(f"Embedding 请求失败: {e}") from e
            data = resp.json()["data"]
            data.sort(key=lambda d: d.get("index", 0))
            vectors.extend(d["embedding"] for d in data)
        mat = np.array(vectors, dtype=np.float32)
        self._dim = mat.shape[1]
        return _normalize_rows(mat)

    @property
    def name(self) -> str:
        return f"openai:{self.model}"


def resolve_embedding_endpoint() -> tuple[str, str]:
    """向量服务的地址与 Key。未单独配置时复用对话那套。"""
    base = settings.embedding_api_base.strip() or settings.api_base
    key = settings.embedding_api_key.strip() or settings.api_key
    return base, key


def build_embedder(
    *,
    provider: str | None = None,
    base: str | None = None,
    key: str | None = None,
    model: str | None = None,
) -> MockEmbedder | OpenAIEmbedder:
    """按 provider 构造 embedder。

    `auto` 刻意等同于 `mock`：向量列是固定维度的，一旦「有 Key 就自动切远程模型」，
    维度会从 512 突变到 1536，历史数据直接失效。所以真实向量必须显式选 `openai`，
    由设置接口负责探测维度并迁移表结构。

    四个关键字参数只给「测试连接」用：传了就覆盖当前配置，不落库、不动全局单例。
    """
    provider = (provider or settings.embedding_provider).lower()
    if provider == "openai":
        if base is None or key is None:
            cur_base, cur_key = resolve_embedding_endpoint()
            base = cur_base if base is None else base
            key = cur_key if key is None else key
        if not key:
            raise EmbeddingError(
                "embedding_provider=openai 但未配置 Key（向量服务 Key 和对话 Key 都是空的）"
            )
        return OpenAIEmbedder(
            base, key, model or settings.embedding_model, settings.request_timeout
        )
    return MockEmbedder(settings.mock_dim)


_embedder = None
_lock = asyncio.Lock()


async def get_embedder():
    global _embedder
    if _embedder is None:
        async with _lock:
            if _embedder is None:
                _embedder = build_embedder()
    return _embedder


def reset_embedder() -> None:
    """配置变更后调用。"""
    global _embedder
    _embedder = None
