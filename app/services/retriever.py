"""检索编排：向量 / 关键词 / 混合（RRF 融合）。

对应 FastGPT 的「混合检索 + 重排」链路，这里用 RRF 做无参数的融合，
不需要额外训练或调用 rerank 模型，简洁且鲁棒。
"""

from __future__ import annotations

import logging
import time

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Chunk, Document
from app.services import rerank as rerank_svc
from app.services import vector_store
from app.services.embedding import get_embedder
from app.services.keyword_store import keyword_store

logger = logging.getLogger(__name__)


def _rrf_fuse(
    rankings: list[list[tuple[str, str, float]]], k: int
) -> list[tuple[str, str, float]]:
    """Reciprocal Rank Fusion: score = Σ 1/(k + rank)。"""
    fused: dict[str, float] = {}
    meta: dict[str, str] = {}
    for ranking in rankings:
        for rank, (cid, did, _score) in enumerate(ranking):
            fused[cid] = fused.get(cid, 0.0) + 1.0 / (k + rank + 1)
            meta[cid] = did
    ordered = sorted(fused.items(), key=lambda kv: -kv[1])
    return [(cid, meta[cid], score) for cid, score in ordered]


async def retrieve(
    db: Session,
    query: str,
    dataset_ids: list[str],
    mode: str | None = None,
    top_k: int | None = None,
) -> tuple[list[dict], float]:
    """返回 (hits, latency_ms)。hit 为 dict，含 chunk 内容与来源文档名。"""
    started = time.perf_counter()
    mode = (mode or settings.retrieval_mode).lower()
    top_k = top_k or settings.top_k
    if not dataset_ids:
        return [], 0.0

    recall_k = max(settings.recall_k, top_k)
    vec_hits: list[tuple[str, str, float]] = []
    kw_hits: list[tuple[str, str, float]] = []

    if mode in ("vector", "hybrid"):
        embedder = await get_embedder()
        q_vec = (await embedder.embed([query]))[0]
        vec_hits = vector_store.search(db, dataset_ids, q_vec, recall_k)

    if mode in ("keyword", "hybrid"):
        kw_hits = keyword_store.search(db, dataset_ids, query, recall_k)

    if mode == "vector":
        merged = [(cid, did, s, "vector") for cid, did, s in vec_hits]
    elif mode == "keyword":
        merged = [(cid, did, s, "keyword") for cid, did, s in kw_hits]
    else:
        fused = _rrf_fuse([vec_hits, kw_hits], settings.rrf_k)
        merged = [(cid, did, s, "hybrid") for cid, did, s in fused]

    merged = merged[: max(top_k, settings.max_context_chunks)]
    if not merged:
        return [], (time.perf_counter() - started) * 1000

    chunk_ids = [m[0] for m in merged]
    rows = db.execute(
        select(Chunk.id, Chunk.content, Chunk.seq, Chunk.document_id, Document.name)
        .join(Document, Document.id == Chunk.document_id)
        .where(Chunk.id.in_(chunk_ids))
    ).all()
    by_id = {r[0]: r for r in rows}

    hits: list[dict] = []
    for cid, did, score, source in merged:
        row = by_id.get(cid)
        if row is None:
            continue
        # 重排分数与 RRF 分数不同量纲，开启重排时不在这一步过滤
        if (
            not settings.rerank_enabled
            and score < settings.score_threshold
            and mode != "hybrid"
        ):
            continue
        hits.append(
            {
                "chunk_id": cid,
                "document_id": did,
                "document_name": row[4],
                "seq": row[2],
                "content": row[1],
                "score": round(float(score), 6),
                "source": source,
            }
        )

    if settings.rerank_enabled and len(hits) > 1:
        # 重排分数可能与原分数不同量纲，先留一份原分数做同分时的 tie-breaker。
        # 本地 bigram 经常大面积 1.0，没有 tie-breaker 就会变成随机顺序。
        base_scores = {h["chunk_id"]: h["score"] for h in hits}
        try:
            scores = await rerank_svc.rerank_scores(
                query, [h["content"] for h in hits]
            )
            for hit, new_score in zip(hits, scores):
                hit["score"] = round(float(new_score), 6)
                hit["source"] = "rerank"
            hits.sort(
                key=lambda h: (-h["score"], -base_scores[h["chunk_id"]])
            )
        except Exception as e:  # noqa: BLE001
            # 重排是增强项，挂了不能让检索整体失败
            logger.warning("重排失败，保留原 RRF 排序: %s", e, exc_info=True)

    return hits[:top_k], (time.perf_counter() - started) * 1000
