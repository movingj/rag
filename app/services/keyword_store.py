"""BM25 关键词检索（对应 FastGPT 的 fullTextRecall）。

同样走内存索引，按知识库维度缓存，写入后失效。
"""

from __future__ import annotations

import math
import threading
from collections import Counter

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Chunk
from app.services.tokenizer import tokenize


class _BM25Index:
    def __init__(self, chunk_ids: list[str], doc_ids: list[str], docs: list[list[str]]):
        self.chunk_ids = chunk_ids
        self.doc_ids = doc_ids
        self.tf: list[Counter] = [Counter(d) for d in docs]
        self.lengths = [len(d) for d in docs]
        self.avg_len = (sum(self.lengths) / len(self.lengths)) if self.lengths else 0.0
        self.n = len(docs)

        df: Counter = Counter()
        for d in docs:
            df.update(set(d))
        self.idf = {
            term: math.log(1 + (self.n - freq + 0.5) / (freq + 0.5))
            for term, freq in df.items()
        }

    def search(self, query: str, top_k: int, k1: float = 1.5, b: float = 0.75):
        terms = tokenize(query)
        if not terms or self.n == 0:
            return []
        scores: list[tuple[str, str, float]] = []
        q_terms = set(terms)
        for i in range(self.n):
            tf = self.tf[i]
            length = self.lengths[i] or 1
            score = 0.0
            for term in q_terms:
                f = tf.get(term)
                if not f:
                    continue
                idf = self.idf.get(term, 0.0)
                denom = f + k1 * (1 - b + b * length / (self.avg_len or 1))
                score += idf * (f * (k1 + 1)) / denom
            if score > 0:
                scores.append((self.chunk_ids[i], self.doc_ids[i], score))
        scores.sort(key=lambda x: -x[2])
        return scores[:top_k]


class KeywordStore:
    def __init__(self) -> None:
        self._cache: dict[str, _BM25Index] = {}
        self._lock = threading.Lock()

    def invalidate(self, dataset_id: str) -> None:
        with self._lock:
            self._cache.pop(dataset_id, None)

    def _load(self, db: Session, dataset_id: str) -> _BM25Index:
        rows = db.execute(
            select(Chunk.id, Chunk.document_id, Chunk.content)
            .where(Chunk.dataset_id == dataset_id)
            .order_by(Chunk.document_id, Chunk.seq)
        ).all()
        ids = [r[0] for r in rows]
        doc_ids = [r[1] for r in rows]
        docs = [tokenize(r[2]) for r in rows]
        return _BM25Index(ids, doc_ids, docs)

    def get(self, db: Session, dataset_id: str) -> _BM25Index:
        with self._lock:
            idx = self._cache.get(dataset_id)
        if idx is not None:
            return idx
        idx = self._load(db, dataset_id)
        with self._lock:
            self._cache[dataset_id] = idx
        return idx

    def search(self, db: Session, dataset_ids: list[str], query: str, top_k: int):
        results: list[tuple[str, str, float]] = []
        for ds_id in dataset_ids:
            idx = self.get(db, ds_id)
            results.extend(idx.search(query, top_k))
        results.sort(key=lambda x: -x[2])
        return results[:top_k]


keyword_store = KeywordStore()
