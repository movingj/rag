"""检索调试接口：不经过大模型，直接看召回结果。"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas import Hit, SearchRequest, SearchResponse
from app.services.retriever import retrieve

router = APIRouter(prefix="/api", tags=["search"])


@router.post("/search", response_model=SearchResponse)
async def search(payload: SearchRequest, db: Session = Depends(get_db)):
    hits, latency = await retrieve(
        db, payload.query, payload.dataset_ids, payload.mode, payload.top_k
    )
    return SearchResponse(
        query=payload.query,
        mode=payload.mode or "",
        hits=[Hit(**h) for h in hits],
        latency_ms=round(latency, 1),
    )
