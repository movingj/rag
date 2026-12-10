"""Rerank 二次重排：对召回候选按与问题的真实相关性重新打分。

为什么放在 RRF 之后：RRF 只融合排名、不看分数，也不理解 query 与 chunk
的语义关系。重排模型把 query + 每个候选一起编码，能纠正"关键词命中但
答非所问"的候选。

两种 provider：
- openai：调用 /rerank 端点，兼容 SiliconFlow / Jina / Cohere 风格的响应
- local：字符 bigram 重叠度，零依赖零成本，用于无 Key 时验证链路

重排失败绝不阻断检索——调用方会捕获异常并保留原 RRF 排序。
"""

from __future__ import annotations

import logging

import httpx

from app.config import settings
from app.services.tokenizer import tokenize

logger = logging.getLogger(__name__)


class RerankError(RuntimeError):
    pass


def resolve_rerank_endpoint() -> tuple[str, str]:
    """专用配置优先，留空依次回退到向量服务、对话服务。"""
    base = (
        settings.rerank_api_base.strip()
        or settings.embedding_api_base.strip()
        or settings.api_base
    )
    key = (
        settings.rerank_api_key.strip()
        or settings.embedding_api_key.strip()
        or settings.api_key
    )
    return base, key


def resolve_endpoint_with(
    base: str | None,
    key: str | None,
    *,
    emb_base: str | None = None,
    emb_key: str | None = None,
    chat_base: str | None = None,
    chat_key: str | None = None,
) -> tuple[str, str]:
    """公开版本，给设置接口回显「本次实际用的地址」用。"""
    return _resolve_with(
        base,
        key,
        emb_base=emb_base,
        emb_key=emb_key,
        chat_base=chat_base,
        chat_key=chat_key,
    )


def _resolve_with(
    base: str | None,
    key: str | None,
    *,
    emb_base: str | None = None,
    emb_key: str | None = None,
    chat_base: str | None = None,
    chat_key: str | None = None,
) -> tuple[str, str]:
    """同一条回退链，但允许用「未保存的」值替换各层配置。"""
    resolved_base = (
        (base if base is not None else settings.rerank_api_base).strip()
        or (emb_base if emb_base is not None else settings.embedding_api_base).strip()
        or (chat_base if chat_base is not None else settings.api_base)
    )
    resolved_key = (
        (key if key is not None else settings.rerank_api_key).strip()
        or (emb_key if emb_key is not None else settings.embedding_api_key).strip()
        or (chat_key if chat_key is not None else settings.api_key)
    )
    return resolved_base, resolved_key


def _local_scores(query: str, documents: list[str]) -> list[float]:
    """本地兜底：query 的 token 有多少比例出现在候选里。"""
    q_tokens = set(tokenize(query))
    if not q_tokens:
        return [0.0] * len(documents)
    scores: list[float] = []
    for doc in documents:
        d_tokens = set(tokenize(doc))
        scores.append(len(q_tokens & d_tokens) / len(q_tokens))
    return scores


async def rerank_scores(
    query: str,
    documents: list[str],
    top_n: int | None = None,
    *,
    provider: str | None = None,
    base: str | None = None,
    key: str | None = None,
    model: str | None = None,
) -> list[float]:
    """返回与 documents 等位的相关性分数（不排序）。

    provider / base / key / model 传了就覆盖当前配置，只给「测试连接」用。
    """
    if not documents:
        return []

    provider = (provider or settings.rerank_provider).strip().lower()
    if provider == "local":
        return _local_scores(query, documents)

    base, key = _resolve_with(base, key)
    model = settings.rerank_model if model is None else model
    if not model.strip():
        raise RerankError("未配置重排模型（rerank_model）")

    payload: dict = {
        "model": model,
        "query": query,
        "documents": documents,
        "return_documents": False,
    }
    if top_n:
        payload["top_n"] = top_n

    url = base.rstrip("/") + "/rerank"
    try:
        async with httpx.AsyncClient(timeout=settings.request_timeout) as client:
            resp = await client.post(
                url,
                json=payload,
                headers={"Authorization": f"Bearer {key}"},
            )
    except httpx.HTTPError as e:
        raise RerankError(f"重排请求失败: {e}") from e

    if resp.status_code >= 400:
        raise RerankError(f"重排接口返回 {resp.status_code}: {resp.text[:200]}")

    try:
        obj = resp.json()
        results = obj.get("results") or []
        scores = [0.0] * len(documents)
        for i, item in enumerate(results):
            idx = item.get("index", i)
            score = item.get("relevance_score", item.get("score", 0.0))
            if isinstance(idx, int) and 0 <= idx < len(scores):
                scores[idx] = float(score)
        return scores
    except (ValueError, TypeError, AttributeError) as e:
        raise RerankError(f"重排响应格式无法解析: {e}") from e


async def probe(
    *,
    enabled: bool | None = None,
    provider: str | None = None,
    base: str | None = None,
    key: str | None = None,
    model: str | None = None,
    emb_base: str | None = None,
    emb_key: str | None = None,
    chat_base: str | None = None,
    chat_key: str | None = None,
) -> tuple[bool, str]:
    """设置页「测试连接」用。

    传了参数就用参数，不读也不改全局 settings——弹窗里改了地址可以先测再存。
    """
    enabled = settings.rerank_enabled if enabled is None else enabled
    if not enabled:
        return True, "未启用"

    provider = (provider or settings.rerank_provider).strip().lower()
    if provider == "local":
        scores = await rerank_scores(
            "连通性测试", ["这是一段用于测试的文本。"], provider="local"
        )
        return True, f"本地 bigram · 得分 {scores[0]:.4f}"

    resolved_base, resolved_key = _resolve_with(
        base,
        key,
        emb_base=emb_base,
        emb_key=emb_key,
        chat_base=chat_base,
        chat_key=chat_key,
    )
    model = settings.rerank_model if model is None else model
    scores = await rerank_scores(
        "连通性测试",
        ["这是一段用于测试的文本。"],
        provider=provider,
        base=resolved_base,
        key=resolved_key,
        model=model,
    )
    return True, f"{model} · 得分 {scores[0]:.4f} · {resolved_base}"
