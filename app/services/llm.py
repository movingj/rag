"""LLM 调用（OpenAI 兼容 /chat/completions，流式）。

未配置 API Key 时自动降级为「抽取式回答」：直接返回检索到的片段，
保证系统在零配置下也能完整跑通「导入 -> 检索 -> 回答」全链路。
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import httpx

from app.config import settings


def llm_configured() -> bool:
    return bool(settings.api_key)


class LLMError(RuntimeError):
    pass


async def chat_stream(
    messages: list[dict],
    temperature: float | None = None,
    max_tokens: int | None = None,
    *,
    base: str | None = None,
    key: str | None = None,
    model: str | None = None,
) -> AsyncIterator[str]:
    """流式产出 token 文本。

    base / key / model 传了就覆盖当前配置，只给「测试连接」用。
    """
    api_base = settings.api_base if base is None else base
    api_key = settings.api_key if key is None else key
    chat_model = settings.chat_model if model is None else model

    url = api_base.rstrip("/") + "/chat/completions"
    payload = {
        "model": chat_model,
        "messages": messages,
        "temperature": settings.temperature if temperature is None else temperature,
        "max_tokens": settings.max_tokens if max_tokens is None else max_tokens,
        "stream": True,
    }
    headers = {"Authorization": f"Bearer {api_key}"}

    try:
        async with httpx.AsyncClient(timeout=settings.request_timeout) as client:
            async with client.stream("POST", url, json=payload, headers=headers) as resp:
                if resp.status_code >= 400:
                    body = (await resp.aread()).decode("utf-8", errors="ignore")
                    raise LLMError(f"LLM 接口返回 {resp.status_code}: {body[:300]}")
                async for line in resp.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        import json

                        obj = json.loads(data)
                        delta = obj["choices"][0].get("delta", {}).get("content")
                        if delta:
                            yield delta
                    except Exception:
                        continue
    except httpx.HTTPError as e:
        raise LLMError(f"LLM 请求失败: {e}") from e


def extractive_answer(question: str, hits: list[dict]) -> str:
    """无 LLM 时的兜底：把最相关的片段整理成回答。"""
    if not hits:
        return "知识库中没有检索到相关内容。请先上传文档，或换一种问法。"
    lines = [
        "当前未配置大模型 API Key，以下是根据检索结果整理的原文摘录：",
        "",
    ]
    for i, h in enumerate(hits, 1):
        snippet = h["content"].strip().replace("\n", " ")
        if len(snippet) > 220:
            snippet = snippet[:220] + "…"
        lines.append(f"[{i}] {snippet}")
        lines.append(f"    —— 出自《{h['document_name']}》")
    lines.append("")
    lines.append("配置 .env 中的 API_KEY 后可获得由大模型生成的归纳回答。")
    return "\n".join(lines)


async def extractive_stream(question: str, hits: list[dict]) -> AsyncIterator[str]:
    text = extractive_answer(question, hits)
    for i in range(0, len(text), 12):
        yield text[i : i + 12]
