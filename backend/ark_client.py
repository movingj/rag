"""外部模型 API：Embedding、Chat、Rerank。全部走 OpenAI 兼容或常见 rerank 协议。"""

import asyncio
import math

import httpx

from . import settings

_chat_client: httpx.AsyncClient | None = None
_embed_client: httpx.AsyncClient | None = None
_rerank_client: httpx.AsyncClient | None = None


def _client(kind: str) -> httpx.AsyncClient:
    global _chat_client, _embed_client, _rerank_client
    mapping = {
        "chat": (settings.CHAT_BASE_URL, settings.CHAT_API_KEY, "_chat_client"),
        "embed": (settings.EMBEDDING_BASE_URL, settings.EMBEDDING_API_KEY, "_embed_client"),
        "rerank": (settings.RERANK_BASE_URL, settings.RERANK_API_KEY, "_rerank_client"),
    }
    base_url, api_key, attr = mapping[kind]
    if not base_url:
        raise RuntimeError(f"未配置 {kind} 的 base_url")
    # httpx 只报 "Request URL is missing an 'http://' or 'https://' protocol"，
    # 看不出是哪个变量填错了，这里提前给出可定位的错误。
    if not base_url.startswith(("http://", "https://")):
        raise RuntimeError(
            f"{kind} 的 base_url 缺少协议头：{base_url!r}。"
            "应为 https:// 开头的完整地址，例如 https://api.example.com/v1"
        )
    existing = {"chat": _chat_client, "embed": _embed_client, "rerank": _rerank_client}[kind]
    if existing is None:
        client = httpx.AsyncClient(
            base_url=base_url,
            headers={"Authorization": f"Bearer {api_key}"} if api_key else {},
            timeout=httpx.Timeout(60.0),
        )
        globals()[attr] = client
        return client
    return existing


async def _post_with_retry(client: httpx.AsyncClient, path: str, payload: dict) -> httpx.Response:
    delay = 1.0
    for attempt in range(6):
        resp = await client.post(path, json=payload)
        if resp.status_code != 429:
            resp.raise_for_status()
            return resp
        if attempt == 5:
            resp.raise_for_status()
        await asyncio.sleep(min(delay, 30.0))
        delay *= 2
    raise RuntimeError("unreachable")


async def embed(texts: list[str], input_type: str | None = None) -> list[list[float]]:
    """批量向量化，按 token 粗估分批，返回顺序与输入一致。

    input_type 仅当 EMBEDDING_USE_INPUT_TYPE=true 时发送，兼容 OpenAI 风格服务。
    """
    if not texts:
        return []
    if not settings.EMBEDDING_MODEL:
        raise RuntimeError("未配置 ARK_EMBEDDING_MODEL")

    batches: list[list[str]] = []
    cur: list[str] = []
    cur_tokens = 0
    for text in texts:
        tokens = max(1, math.ceil(len(text) / 1.6))
        if cur and cur_tokens + tokens > 8000:
            batches.append(cur)
            cur, cur_tokens = [text], tokens
        else:
            cur.append(text)
            cur_tokens += tokens
    if cur:
        batches.append(cur)

    client = _client("embed")
    vectors: list[list[float]] = []
    for batch in batches:
        payload = {"model": settings.EMBEDDING_MODEL, "input": batch}
        if settings.EMBEDDING_USE_INPUT_TYPE and input_type:
            payload["input_type"] = input_type
        resp = await _post_with_retry(client, "/embeddings", payload)
        data = resp.json()["data"]
        data.sort(key=lambda x: x.get("index", 0))
        vectors.extend(item["embedding"] for item in data)

    expected = settings.EMBEDDING_DIM
    for vector in vectors:
        if len(vector) != expected:
            raise RuntimeError(
                f"Embedding 维度不匹配：期望 {expected}，实际 {len(vector)}。"
                "请检查 EMBEDDING_DIM 是否与模型输出一致。"
            )
    return vectors


async def chat(messages: list[dict]) -> str:
    resp = await _post_with_retry(
        _client("chat"),
        "/chat/completions",
        {
            "model": settings.CHAT_MODEL,
            "messages": messages,
            "temperature": 0.3,
        },
    )
    return resp.json()["choices"][0]["message"]["content"]


async def rerank(query: str, documents: list[str], top_n: int) -> list[tuple[int, float]]:
    """返回 [(原索引, 相关性分数), ...]。未配置 rerank 时返回原顺序。"""
    if not settings.RERANK_BASE_URL or not documents:
        return [(i, 1.0) for i in range(min(top_n, len(documents)))]

    payload = {
        "model": settings.RERANK_MODEL,
        "query": query,
        "documents": documents,
        "top_n": top_n,
    }
    resp = await _post_with_retry(_client("rerank"), "/rerank", payload)
    results = resp.json().get("results", [])
    return [(int(item["index"]), float(item.get("relevance_score", 0.0))) for item in results]


async def aclose() -> None:
    for client in (_chat_client, _embed_client, _rerank_client):
        if client is not None:
            await client.aclose()
