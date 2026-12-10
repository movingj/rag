"""文档入库流水线（对应 FastGPT 的「训练/索引」队列）。

流程：读取原文件 -> 解析文本 -> 切分 -> 向量化 -> 落库 -> 失效缓存重建索引
"""

from __future__ import annotations

import logging
import traceback
from pathlib import Path

from sqlalchemy import delete

from app.config import settings
from app.database import SessionLocal
from app.models import Chunk, Document
from app.services import parser, splitter
from app.services.embedding import get_embedder
from app.services.keyword_store import keyword_store

logger = logging.getLogger(__name__)

UPLOAD_DIR = settings.data_dir / "uploads"


def _ensure_upload_dir() -> Path:
    """按需创建上传目录。

    不在模块导入时创建：Vercel 上如果目录不可写，导入失败会让整个应用
    所有接口都 500。改成用到时才创建，失败也只影响上传功能。
    """
    try:
        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise RuntimeError(
            f"上传目录不可写：{UPLOAD_DIR}（{e}）。"
            "Vercel 上只有 /tmp 可写，请确认 VERCEL=1 已注入。"
        ) from e
    return UPLOAD_DIR


def raw_path(document: Document) -> Path:
    return _ensure_upload_dir() / f"{document.id}.{document.source_type}"


def save_raw(document: Document, data: bytes) -> None:
    raw_path(document).write_bytes(data)


async def process_document(document_id: str) -> None:
    db = SessionLocal()
    try:
        doc = db.get(Document, document_id)
        if doc is None:
            return

        doc.status = "processing"
        doc.error = ""
        db.commit()

        path = raw_path(doc)
        if not path.exists():
            raise FileNotFoundError(f"原始文件不存在: {path.name}")

        text = parser.parse(doc.name, path.read_bytes())
        if not text.strip():
            raise ValueError("未能从文件中提取到文本内容")

        chunks = splitter.split_text(
            text,
            size=settings.chunk_size,
            overlap=settings.chunk_overlap,
            min_size=settings.min_chunk_size,
        )
        if not chunks:
            raise ValueError("切分后没有产生有效片段")

        embedder = await get_embedder()
        vectors = await embedder.embed(chunks)

        # 重建该文档的 chunk
        db.execute(delete(Chunk).where(Chunk.document_id == doc.id))
        db.add_all(
            Chunk(
                dataset_id=doc.dataset_id,
                document_id=doc.id,
                seq=i,
                content=chunk,
                embedding=vectors[i].tolist(),
            )
            for i, chunk in enumerate(chunks)
        )
        doc.chunk_count = len(chunks)
        doc.status = "ready"
        db.commit()

        keyword_store.invalidate(doc.dataset_id)
        logger.info("文档 %s 入库完成，%d 个片段", doc.name, len(chunks))

    except Exception as e:  # noqa: BLE001
        logger.error("文档入库失败: %s\n%s", e, traceback.format_exc())
        db.rollback()
        doc = db.get(Document, document_id)
        if doc is not None:
            doc.status = "error"
            doc.error = str(e)[:500]
            db.commit()
    finally:
        db.close()
