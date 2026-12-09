"""RAG 主链路：检索 -> 组装 Prompt -> 生成。

对应 FastGPT 的「知识库搜索 + AI 对话」组合节点。
"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator

from sqlalchemy.orm import Session

from app.config import settings
from app.services import llm
from app.services.retriever import retrieve

SYSTEM_PROMPT = (
    "你是一个严谨的知识库问答助手。请严格依据【参考知识】回答用户问题。\n"
    "要求：\n"
    "1. 只使用参考知识中的信息，不要编造；\n"
    "2. 如果参考知识不足以回答，直接说明「根据已有知识库无法回答该问题」，并指出缺少什么信息；\n"
    "3. 引用信息时在句末标注来源编号，如 [1][2]；\n"
    "4. 用简洁的中文回答，条理清晰。"
)


def build_context(hits: list[dict], max_chunks: int | None = None) -> str:
    max_chunks = max_chunks or settings.max_context_chunks
    parts = []
    for i, h in enumerate(hits[:max_chunks], 1):
        parts.append(f"[{i}] 来源：《{h['document_name']}》 第 {h['seq'] + 1} 段\n{h['content']}")
    return "\n\n".join(parts)


def build_messages(question: str, hits: list[dict], history: list[dict] | None = None) -> list[dict]:
    context = build_context(hits)
    messages: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}]
    if history:
        messages.extend(history[-6:])
    messages.append(
        {
            "role": "user",
            "content": f"【参考知识】\n{context}\n\n【用户问题】\n{question}",
        }
    )
    return messages


def to_citations(hits: list[dict]) -> list[dict]:
    citations = []
    for i, h in enumerate(hits[: settings.max_context_chunks], 1):
        snippet = h["content"].strip().replace("\n", " ")
        citations.append(
            {
                "index": i,
                "chunk_id": h["chunk_id"],
                "document_name": h["document_name"],
                "score": h["score"],
                "snippet": snippet[:160] + ("…" if len(snippet) > 160 else ""),
            }
        )
    return citations


async def answer_stream(
    db: Session,
    question: str,
    dataset_ids: list[str],
    mode: str | None = None,
    top_k: int | None = None,
    history: list[dict] | None = None,
) -> AsyncIterator[tuple[str, dict]]:
    """产出 (event, payload) 元组，供 API 层转成 SSE。"""
    started = time.perf_counter()
    hits, _retrieval_ms = await retrieve(db, question, dataset_ids, mode, top_k)
    citations = to_citations(hits)

    yield "citations", {"citations": citations}

    if not llm.llm_configured():
        async for delta in llm.extractive_stream(question, hits):
            yield "delta", {"text": delta}
    else:
        messages = build_messages(question, hits, history)
        async for delta in llm.chat_stream(messages):
            yield "delta", {"text": delta}

    yield "done", {"latency_ms": round((time.perf_counter() - started) * 1000, 1)}


async def answer(
    db: Session,
    question: str,
    dataset_ids: list[str],
    mode: str | None = None,
    top_k: int | None = None,
    history: list[dict] | None = None,
) -> tuple[str, list[dict], float]:
    started = time.perf_counter()
    hits, _ = await retrieve(db, question, dataset_ids, mode, top_k)
    citations = to_citations(hits)
    if not llm.llm_configured():
        text = llm.extractive_answer(question, hits)
    else:
        buf: list[str] = []
        async for delta in llm.chat_stream(build_messages(question, hits, history)):
            buf.append(delta)
        text = "".join(buf)
    return text, citations, round((time.perf_counter() - started) * 1000, 1)
