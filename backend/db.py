"""数据访问层：Neon Postgres + pgvector + 全文索引；无 DATABASE_URL 时降级内存库。"""

from dataclasses import dataclass
from datetime import datetime, timezone

import numpy as np
from sqlalchemy import create_engine, text

from . import settings


@dataclass
class HybridHit:
    chunk_id: str
    document_id: str
    text: str
    score: float


class PgStore:
    """生产/演示部署使用：一份 Postgres 同时做元数据、向量与全文检索。"""

    def __init__(self, dsn: str, dim: int):
        self.dim = dim
        self.engine = create_engine(dsn, pool_pre_ping=True, pool_size=2, max_overflow=2)
        self._init_schema()

    def _init_schema(self) -> None:
        ddl = f"""
        CREATE EXTENSION IF NOT EXISTS vector;
        CREATE TABLE IF NOT EXISTS documents (
            id TEXT PRIMARY KEY,
            filename TEXT NOT NULL,
            size BIGINT NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'pending',
            progress INTEGER NOT NULL DEFAULT 0,
            error TEXT,
            content BYTEA,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        CREATE TABLE IF NOT EXISTS chunks (
            id BIGSERIAL PRIMARY KEY,
            document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
            text TEXT NOT NULL,
            embedding vector({self.dim}) NOT NULL,
            tsv TSVECTOR GENERATED ALWAYS AS (to_tsvector('simple'::regconfig, text)) STORED
        );
        CREATE INDEX IF NOT EXISTS chunks_embedding_hnsw
            ON chunks USING hnsw (embedding vector_cosine_ops);
        CREATE INDEX IF NOT EXISTS chunks_tsv_gin ON chunks USING gin (tsv);
        """
        with self.engine.begin() as conn:
            for statement in [s.strip() for s in ddl.split(";") if s.strip()]:
                conn.execute(text(statement))

    def create_document(self, doc_id: str, filename: str, size: int, content: bytes = b"") -> None:
        with self.engine.begin() as conn:
            conn.execute(
                text("""INSERT INTO documents (id, filename, size, status, progress, content)
                        VALUES (:id, :filename, :size, 'pending', 0, :content)
                        ON CONFLICT (id) DO NOTHING"""),
                {"id": doc_id, "filename": filename, "size": size, "content": content},
            )

    def get_document_content(self, doc_id: str) -> bytes | None:
        with self.engine.connect() as conn:
            row = conn.execute(
                text("SELECT content FROM documents WHERE id=:id"), {"id": doc_id}
            ).first()
        if row is None or row[0] is None:
            return None
        return bytes(row[0])

    def update_document(self, doc_id: str, status: str, progress: int, error: str = "") -> None:
        with self.engine.begin() as conn:
            conn.execute(
                text("""UPDATE documents SET status=:status, progress=:progress, error=:error
                        WHERE id=:id"""),
                {"id": doc_id, "status": status, "progress": progress, "error": error or None},
            )

    def replace_chunks(self, doc_id: str, texts: list[str], vectors: list[list[float]]) -> None:
        vec_literal = lambda v: "[" + ",".join(f"{x:.6f}" for x in v) + "]"
        with self.engine.begin() as conn:
            conn.execute(text("DELETE FROM chunks WHERE document_id=:id"), {"id": doc_id})
            for i, (chunk_text, vector) in enumerate(zip(texts, vectors)):
                conn.execute(
                    text("""INSERT INTO chunks (document_id, text, embedding)
                            VALUES (:doc, :text, CAST(:vec AS vector))"""),
                    {"doc": doc_id, "text": chunk_text, "vec": vec_literal(vector)},
                )
            conn.execute(
                text("UPDATE documents SET status='ready', progress=100 WHERE id=:id"),
                {"id": doc_id},
            )

    def list_documents(self, limit: int = 100, offset: int = 0) -> list[dict]:
        with self.engine.connect() as conn:
            rows = conn.execute(
                text("""SELECT id, filename, size, status, progress, error, created_at
                        FROM documents ORDER BY created_at DESC LIMIT :limit OFFSET :offset"""),
                {"limit": limit, "offset": offset},
            ).mappings().all()
        return [
            {
                "id": r["id"],
                "filename": r["filename"],
                "size": r["size"],
                "status": r["status"],
                "progress": r["progress"],
                "error": r["error"],
                "created_at": r["created_at"].isoformat() if r["created_at"] else None,
            }
            for r in rows
        ]

    def count_documents(self) -> int:
        with self.engine.connect() as conn:
            return int(conn.execute(text("SELECT count(*) FROM documents")).scalar_one())

    def count_chunks(self) -> int:
        with self.engine.connect() as conn:
            return int(conn.execute(text("SELECT count(*) FROM chunks")).scalar_one())

    def delete_document(self, doc_id: str) -> bool:
        with self.engine.begin() as conn:
            result = conn.execute(text("DELETE FROM documents WHERE id=:id"), {"id": doc_id})
        return result.rowcount > 0

    def hybrid_search(self, query: str, query_vec: list[float], top_k: int = 3,
                      candidate_n: int = 20) -> list[HybridHit]:
        vec_literal = "[" + ",".join(f"{x:.6f}" for x in query_vec) + "]"
        sql = text("""
            WITH vec AS (
                SELECT id,
                       ROW_NUMBER() OVER (ORDER BY embedding <=> CAST(:vec AS vector)) AS rank
                FROM chunks
                ORDER BY embedding <=> CAST(:vec AS vector)
                LIMIT :n
            ),
            txt AS (
                SELECT id,
                       ROW_NUMBER() OVER (ORDER BY ts_rank(tsv, plainto_tsquery('simple'::regconfig, :q)) DESC) AS rank
                FROM chunks
                WHERE tsv @@ plainto_tsquery('simple'::regconfig, :q)
                LIMIT :n
            )
            SELECT c.id, c.document_id, c.text,
                   COALESCE(1.0 / (60 + v.rank), 0) + COALESCE(1.0 / (60 + t.rank), 0) AS score
            FROM chunks c
            LEFT JOIN vec v ON v.id = c.id
            LEFT JOIN txt t ON t.id = c.id
            WHERE v.id IS NOT NULL OR t.id IS NOT NULL
            ORDER BY score DESC
            LIMIT :top_k
        """)
        params = {"vec": vec_literal, "q": query, "n": candidate_n, "top_k": top_k}
        with self.engine.connect() as conn:
            rows = conn.execute(sql, params).mappings().all()
        return [
            HybridHit(str(r["id"]), r["document_id"], r["text"], float(r["score"]))
            for r in rows
        ]


class MemoryStore:
    """本地开发/测试用：无需数据库，重启即丢失。"""

    def __init__(self):
        self.docs: dict[str, dict] = {}
        self.chunks: dict[str, list[dict]] = {}

    def create_document(self, doc_id: str, filename: str, size: int, content: bytes = b"") -> None:
        self.docs[doc_id] = {
            "id": doc_id, "filename": filename, "size": size,
            "status": "pending", "progress": 0, "error": None,
            "content": content,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        self.chunks[doc_id] = []

    def get_document_content(self, doc_id: str) -> bytes | None:
        doc = self.docs.get(doc_id)
        return doc["content"] if doc else None

    def update_document(self, doc_id: str, status: str, progress: int, error: str = "") -> None:
        if doc_id in self.docs:
            self.docs[doc_id].update(status=status, progress=progress, error=error or None)

    def replace_chunks(self, doc_id: str, texts: list[str], vectors: list[list[float]]) -> None:
        self.chunks[doc_id] = [
            {"id": f"{doc_id}:{i}", "text": t, "vector": np.asarray(v, dtype=np.float32)}
            for i, (t, v) in enumerate(zip(texts, vectors))
        ]
        self.update_document(doc_id, "ready", 100)

    def list_documents(self, limit: int = 100, offset: int = 0) -> list[dict]:
        docs = sorted(self.docs.values(), key=lambda d: d["created_at"], reverse=True)
        return [
            {k: v for k, v in d.items() if k != "content"}
            for d in docs[offset : offset + limit]
        ]

    def count_documents(self) -> int:
        return len(self.docs)

    def count_chunks(self) -> int:
        return sum(len(v) for v in self.chunks.values())

    def delete_document(self, doc_id: str) -> bool:
        if doc_id not in self.docs:
            return False
        del self.docs[doc_id]
        self.chunks.pop(doc_id, None)
        return True

    def hybrid_search(self, query: str, query_vec: list[float], top_k: int = 3,
                      candidate_n: int = 20) -> list[HybridHit]:
        q = np.asarray(query_vec, dtype=np.float32)
        q_norm = q / (np.linalg.norm(q) + 1e-12)
        terms = set(query.lower().split())
        vec_ranks: list[tuple[str, float]] = []
        txt_ranks: list[tuple[str, float]] = []
        for doc_id, chunks in self.chunks.items():
            for i, chunk in enumerate(chunks):
                v = chunk["vector"] / (np.linalg.norm(chunk["vector"]) + 1e-12)
                vec_ranks.append((f"{chunk['id']}#{i}", float(v @ q_norm)))
                text_terms = set(chunk["text"].lower().split())
                overlap = len(terms & text_terms)
                if overlap:
                    txt_ranks.append((f"{chunk['id']}#{i}", float(overlap)))
        vec_ranks.sort(key=lambda x: x[1], reverse=True)
        txt_ranks.sort(key=lambda x: x[1], reverse=True)
        scores: dict[str, float] = {}
        for rank, (key, _) in enumerate(vec_ranks[:candidate_n], 1):
            scores[key] = scores.get(key, 0) + 1.0 / (60 + rank)
        for rank, (key, _) in enumerate(txt_ranks[:candidate_n], 1):
            scores[key] = scores.get(key, 0) + 1.0 / (60 + rank)
        ordered = sorted(scores.items(), key=lambda x: x[1], reverse=True)[:top_k]
        lookup = {c["id"]: (doc_id, c["text"]) for doc_id, cs in self.chunks.items() for c in cs}
        hits = []
        for key, score in ordered:
            chunk_id = key.split("#")[0]
            if chunk_id in lookup:
                doc_id, text = lookup[chunk_id]
                hits.append(HybridHit(chunk_id, doc_id, text, score))
        return hits


def _is_placeholder_dsn(dsn: str) -> bool:
    """识别常见的占位符连接串，避免启动时卡在 DNS 解析上。"""
    lowered = dsn.lower()
    return any(
        token in lowered
        for token in (
            "@host:",
            "user:password@",
            "example.com",
            "your-",
            "changeme",
            "<database",
        )
    )


def _normalize_dsn(dsn: str) -> str:
    """统一成 psycopg3 驱动；项目只装了 psycopg[binary]，没有 psycopg2。"""
    if dsn.startswith("postgres://"):
        dsn = "postgresql://" + dsn[len("postgres://"):]
    if dsn.startswith("postgresql://"):
        dsn = "postgresql+psycopg://" + dsn[len("postgresql://"):]
    return dsn


def create_store() -> PgStore | MemoryStore:
    dsn = (settings.DATABASE_URL or "").strip()
    if not dsn:
        print("[db] 未配置 DATABASE_URL，使用内存存储（重启后数据丢失）", flush=True)
        return MemoryStore()
    if _is_placeholder_dsn(dsn):
        print("[db] DATABASE_URL 仍是占位符，使用内存存储（重启后数据丢失）", flush=True)
        return MemoryStore()
    try:
        return PgStore(_normalize_dsn(dsn), settings.EMBEDDING_DIM)
    except Exception as exc:
        print(f"[db] 连接 DATABASE_URL 失败，降级为内存存储：{exc}", flush=True)
        return MemoryStore()
