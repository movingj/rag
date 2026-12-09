"""文档（Document）接口：上传、列表、删除、重索引、查看片段。"""

from __future__ import annotations

import logging

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import Chunk, Dataset, Document
from app.schemas import ChunkOut, DocumentOut
from app.services import ingest, parser
from app.services.keyword_store import keyword_store

router = APIRouter(tags=["documents"])
logger = logging.getLogger(__name__)

MAX_FILE_SIZE = 20 * 1024 * 1024  # 20MB
ALLOWED_EXT = parser.SUPPORTED_EXT


@router.post("/api/datasets/{dataset_id}/documents", response_model=list[DocumentOut])
async def upload_documents(
    dataset_id: str,
    background: BackgroundTasks,
    files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
):
    ds = db.get(Dataset, dataset_id)
    if ds is None:
        raise HTTPException(404, "知识库不存在")

    created: list[Document] = []
    for f in files:
        ext = parser.guess_type(f.filename or "untitled.txt")
        if ext not in ALLOWED_EXT:
            raise HTTPException(400, f"不支持的文件类型: .{ext}")
        data = await f.read()
        if len(data) > MAX_FILE_SIZE:
            raise HTTPException(400, f"{f.filename} 超过 20MB 限制")
        if not data:
            continue

        doc = Document(
            dataset_id=dataset_id,
            name=f.filename or f"untitled.{ext}",
            source_type=ext,
            size=len(data),
            status="pending",
        )
        db.add(doc)
        db.flush()
        ingest.save_raw(doc, data)
        created.append(doc)

    db.commit()
    for doc in created:
        db.refresh(doc)
        if settings.vercel:
            # Serverless 函数返回后不保证后台任务还能执行，必须同步等索引完成
            await ingest.process_document(doc.id)
            db.refresh(doc)
        else:
            background.add_task(ingest.process_document, doc.id)

    return [DocumentOut.model_validate(d) for d in created]


@router.get("/api/datasets/{dataset_id}/documents", response_model=list[DocumentOut])
def list_documents(dataset_id: str, db: Session = Depends(get_db)):
    rows = db.scalars(
        select(Document)
        .where(Document.dataset_id == dataset_id)
        .order_by(Document.created_at.desc())
    ).all()
    return [DocumentOut.model_validate(d) for d in rows]


@router.get("/api/documents/{document_id}", response_model=DocumentOut)
def get_document(document_id: str, db: Session = Depends(get_db)):
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(404, "文档不存在")
    return DocumentOut.model_validate(doc)


@router.get("/api/documents/{document_id}/chunks", response_model=list[ChunkOut])
def list_chunks(document_id: str, db: Session = Depends(get_db)):
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(404, "文档不存在")
    rows = db.scalars(
        select(Chunk).where(Chunk.document_id == document_id).order_by(Chunk.seq)
    ).all()
    return [
        ChunkOut(
            id=c.id, document_id=c.document_id, document_name=doc.name, seq=c.seq, content=c.content
        )
        for c in rows
    ]


@router.post("/api/documents/{document_id}/reindex", response_model=DocumentOut)
async def reindex_document(
    document_id: str, background: BackgroundTasks, db: Session = Depends(get_db)
):
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(404, "文档不存在")
    doc.status = "pending"
    doc.error = ""
    db.commit()
    background.add_task(ingest.process_document, document_id)
    db.refresh(doc)
    return DocumentOut.model_validate(doc)


@router.delete("/api/documents/{document_id}", status_code=204)
def delete_document(document_id: str, db: Session = Depends(get_db)):
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(404, "文档不存在")
    dataset_id = doc.dataset_id
    ingest.raw_path(doc).unlink(missing_ok=True)
    db.delete(doc)
    db.commit()
    # 向量存在 chunks 表里，随文档级联删除，无需额外失效；
    # BM25 是进程内索引，必须失效让下次检索重建。
    # 注意：commit 之后删除已经不可逆，缓存失效失败不应让接口报 500，
    # 否则前端提示"删除失败"但数据其实没了，用户会反复点。
    try:
        keyword_store.invalidate(dataset_id)
    except Exception:  # noqa: BLE001
        logger.warning("BM25 索引失效失败 dataset=%s", dataset_id, exc_info=True)
    return None
