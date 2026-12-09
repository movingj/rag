"""知识库（Dataset）接口。"""

import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Chunk, Dataset, Document
from app.schemas import DatasetCreate, DatasetOut, DatasetUpdate
from app.services.embedding import get_embedder
from app.services.keyword_store import keyword_store

router = APIRouter(prefix="/api/datasets", tags=["datasets"])
logger = logging.getLogger(__name__)


def _to_out(db: Session, ds: Dataset) -> DatasetOut:
    doc_count = db.scalar(
        select(func.count()).select_from(Document).where(Document.dataset_id == ds.id)
    )
    chunk_count = db.scalar(
        select(func.count()).select_from(Chunk).where(Chunk.dataset_id == ds.id)
    )
    return DatasetOut(
        id=ds.id,
        name=ds.name,
        description=ds.description,
        embedding_model=ds.embedding_model,
        document_count=doc_count or 0,
        chunk_count=chunk_count or 0,
        created_at=ds.created_at,
    )


@router.post("", response_model=DatasetOut, status_code=201)
async def create_dataset(payload: DatasetCreate, db: Session = Depends(get_db)):
    embedder = await get_embedder()
    ds = Dataset(
        name=payload.name.strip(),
        description=payload.description.strip(),
        embedding_model=embedder.name,
    )
    db.add(ds)
    db.commit()
    db.refresh(ds)
    return _to_out(db, ds)


@router.get("", response_model=list[DatasetOut])
def list_datasets(db: Session = Depends(get_db)):
    rows = db.scalars(select(Dataset).order_by(Dataset.created_at.desc())).all()
    return [_to_out(db, ds) for ds in rows]


@router.get("/{dataset_id}", response_model=DatasetOut)
def get_dataset(dataset_id: str, db: Session = Depends(get_db)):
    ds = db.get(Dataset, dataset_id)
    if ds is None:
        raise HTTPException(404, "知识库不存在")
    return _to_out(db, ds)


@router.patch("/{dataset_id}", response_model=DatasetOut)
def update_dataset(dataset_id: str, payload: DatasetUpdate, db: Session = Depends(get_db)):
    ds = db.get(Dataset, dataset_id)
    if ds is None:
        raise HTTPException(404, "知识库不存在")
    updates = payload.model_dump(exclude_none=True)
    if "name" in updates:
        name = updates["name"].strip()
        if not name:
            raise HTTPException(400, "知识库名称不能为空")
        updates["name"] = name
    for k, v in updates.items():
        setattr(ds, k, v)
    db.commit()
    db.refresh(ds)
    return _to_out(db, ds)


@router.delete("/{dataset_id}", status_code=204)
def delete_dataset(dataset_id: str, db: Session = Depends(get_db)):
    ds = db.get(Dataset, dataset_id)
    if ds is None:
        raise HTTPException(404, "知识库不存在")
    db.delete(ds)
    db.commit()
    try:
        keyword_store.invalidate(dataset_id)
    except Exception:  # noqa: BLE001
        logger.warning("BM25 索引失效失败 dataset=%s", dataset_id, exc_info=True)
    return None
