"""向量检索：直接交给 pgvector 在数据库里算。

上一版用 numpy 在内存里做余弦检索，换到 PostgreSQL 后这个文件变得非常薄——
`<=>` 就是 pgvector 的余弦距离算子，`ORDER BY embedding <=> :q LIMIT k`
走的就是 HNSW 索引。

换向量库时只需要改这里。
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Chunk


def search(
    db: Session,
    dataset_ids: list[str],
    query_vec: list[float] | "object",
    top_k: int,
) -> list[tuple[str, str, float]]:
    """返回 [(chunk_id, document_id, cosine_similarity)]，按相似度降序。

    pgvector 的 cosine_distance 返回 1 - cos_sim，所以这里换回相似度，
    和上一版的内存实现保持同样的口径（越大越相关）。
    """
    if not dataset_ids or top_k <= 0:
        return []

    vec = query_vec.tolist() if hasattr(query_vec, "tolist") else list(query_vec)
    distance = Chunk.embedding.cosine_distance(vec)

    rows = db.execute(
        select(Chunk.id, Chunk.document_id, distance.label("distance"))
        .where(Chunk.dataset_id.in_(dataset_ids), Chunk.embedding.is_not(None))
        .order_by(distance)
        .limit(top_k)
    ).all()

    return [(r[0], r[1], 1.0 - float(r[2])) for r in rows]
