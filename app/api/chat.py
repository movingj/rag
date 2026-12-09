"""对话接口：SSE 流式 RAG 问答。"""

from __future__ import annotations

import json
import uuid

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.database import SessionLocal, get_db
from app.models import ChatMessage, QueryLog
from app.schemas import ChatRequest, ChatResponse, Citation
from app.services import rag

router = APIRouter(prefix="/api/chat", tags=["chat"])


def _load_history(db: Session, conversation_id: str) -> list[dict]:
    rows = db.scalars(
        select(ChatMessage)
        .where(ChatMessage.conversation_id == conversation_id)
        .order_by(ChatMessage.created_at.desc())
        .limit(6)
    ).all()
    return [{"role": r.role, "content": r.content} for r in reversed(rows)]


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.post("")
async def chat(payload: ChatRequest, db: Session = Depends(get_db)):
    if not payload.dataset_ids:
        raise HTTPException(400, "请至少选择一个知识库")

    conversation_id = payload.conversation_id or uuid.uuid4().hex
    history = _load_history(db, conversation_id) if payload.conversation_id else []

    # 落库用户提问（带上知识库，便于按库列出历史会话）
    db.add(
        ChatMessage(
            conversation_id=conversation_id,
            dataset_ids=",".join(payload.dataset_ids),
            role="user",
            content=payload.question,
        )
    )
    db.commit()

    if not payload.stream:
        answer, citations, latency = await rag.answer(
            db, payload.question, payload.dataset_ids, payload.mode, payload.top_k, history
        )
        db.add(
            ChatMessage(conversation_id=conversation_id, role="assistant", content=answer)
        )
        db.add(
            QueryLog(
                dataset_ids=",".join(payload.dataset_ids),
                question=payload.question,
                mode=payload.mode or "",
                latency_ms=latency,
            )
        )
        db.commit()
        return ChatResponse(
            answer=answer,
            citations=[Citation(**c) for c in citations],
            conversation_id=conversation_id,
            latency_ms=latency,
        )

    async def event_gen():
        full: list[str] = []
        session = SessionLocal()
        try:
            yield _sse("meta", {"conversation_id": conversation_id})
            async for event, data in rag.answer_stream(
                session,
                payload.question,
                payload.dataset_ids,
                payload.mode,
                payload.top_k,
                history,
            ):
                if event == "delta":
                    full.append(data["text"])
                if event == "done":
                    answer_text = "".join(full)
                    session.add(
                        ChatMessage(
                            conversation_id=conversation_id,
                            dataset_ids=",".join(payload.dataset_ids),
                            role="assistant",
                            content=answer_text,
                        )
                    )
                    session.add(
                        QueryLog(
                            dataset_ids=",".join(payload.dataset_ids),
                            question=payload.question,
                            mode=payload.mode or "",
                            latency_ms=data.get("latency_ms", 0.0),
                        )
                    )
                    session.commit()
                    yield _sse("done", {**data, "conversation_id": conversation_id})
                else:
                    yield _sse(event, data)
        except Exception as e:  # noqa: BLE001
            yield _sse("error", {"message": str(e)[:500]})
        finally:
            session.close()

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@router.get("/conversations")
def list_conversations(dataset_id: str | None = None, db: Session = Depends(get_db)):
    """按知识库列出历史会话。不传 dataset_id 则返回全部。"""
    rows = db.scalars(select(ChatMessage).order_by(ChatMessage.created_at)).all()
    groups: dict[str, dict] = {}
    for r in rows:
        # 旧数据没有 dataset_ids，视为未归属，任何知识库下都能看到
        if dataset_id and r.dataset_ids and dataset_id not in r.dataset_ids.split(","):
            continue
        g = groups.setdefault(
            r.conversation_id,
            {
                "id": r.conversation_id,
                "title": "",
                "message_count": 0,
                "last_at": r.created_at,
                "dataset_ids": r.dataset_ids or "",
            },
        )
        g["message_count"] += 1
        g["last_at"] = r.created_at
        if r.role == "user" and not g["title"]:
            g["title"] = r.content.strip().replace("\n", " ")[:60] or "（空问题）"
    return sorted(groups.values(), key=lambda g: g["last_at"], reverse=True)


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: str, db: Session = Depends(get_db)):
    db.execute(delete(ChatMessage).where(ChatMessage.conversation_id == conversation_id))
    db.commit()
    return None


@router.get("/conversations/{conversation_id}/messages")
def get_messages(conversation_id: str, db: Session = Depends(get_db)):
    rows = db.scalars(
        select(ChatMessage)
        .where(ChatMessage.conversation_id == conversation_id)
        .order_by(ChatMessage.created_at)
    ).all()
    return [
        {"role": r.role, "content": r.content, "created_at": r.created_at} for r in rows
    ]
