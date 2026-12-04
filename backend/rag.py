"""RAG 编排：入库、混合检索、重排、问答。"""

import uuid

from . import ark_client, chunking, db, parsers


async def ingest_document(
    store: db.PgStore | db.MemoryStore,
    doc_id: str,
    filename: str,
    data: bytes | None,
    chunk_size: int = 500,
    overlap: int = 50,
) -> int:
    """解析 → 切分 → 向量化 → 写库。异步导入回调与同步入库共用。

    data 为 None 时表示文档已由 API 落库（异步队列场景），从存储中读取。
    """
    if data is None:
        data = store.get_document_content(doc_id)
        if data is None:
            raise ValueError(f"文档内容不存在: {doc_id}")
    else:
        store.create_document(doc_id, filename, len(data), data)
    store.update_document(doc_id, "processing", 10)

    text = parsers.parse_document(filename, data)
    if not text.strip():
        store.update_document(doc_id, "failed", 0, "未解析出文本内容")
        raise ValueError("未解析出文本内容（扫描件请确认 OCR 可用）")

    store.update_document(doc_id, "embedding", 50)
    texts = chunking.chunk_text(text, chunk_size, overlap)
    vectors = await ark_client.embed(texts, input_type="document")

    store.replace_chunks(doc_id, texts, vectors)
    return len(texts)


async def ingest_texts(
    store: db.PgStore | db.MemoryStore, texts: list[str], doc_id: str | None = None
) -> tuple[str, int]:
    doc_id = doc_id or uuid.uuid4().hex[:16]
    store.create_document(doc_id, "text-input", 0)
    store.update_document(doc_id, "processing", 30)
    vectors = await ark_client.embed(texts, input_type="document")
    store.replace_chunks(doc_id, texts, vectors)
    return doc_id, len(texts)


async def retrieve(
    store: db.PgStore | db.MemoryStore, query: str, top_k: int = 3
) -> list[dict]:
    (query_vec,) = await ark_client.embed([query], input_type="query")
    hits = store.hybrid_search(query, query_vec, top_k=top_k, candidate_n=20)
    if not hits:
        return []

    ranked = await ark_client.rerank(query, [h.text for h in hits], top_k)
    results = []
    for index, score in ranked:
        if 0 <= index < len(hits):
            hit = hits[index]
            results.append(
                {
                    "id": hit.chunk_id,
                    "document_id": hit.document_id,
                    "text": hit.text,
                    "score": round(score, 6),
                }
            )
    return results


PROMPT = """你是一个知识库问答助手。请仅根据下面的参考资料回答问题；如果资料中没有相关信息，
请明确说明“知识库中未找到相关信息”。

参考资料：
{context}

问题：{question}
回答："""


async def answer(store: db.PgStore | db.MemoryStore, question: str, top_k: int = 3) -> dict:
    hits = await retrieve(store, question, top_k)
    if not hits:
        return {"answer": "知识库中没有相关内容，请先导入文档。", "sources": []}
    context = "\n\n".join(f"[{i + 1}] {h['text']}" for i, h in enumerate(hits))
    reply = await ark_client.chat(
        [{"role": "user", "content": PROMPT.format(context=context, question=question)}]
    )
    return {"answer": reply, "sources": hits}
