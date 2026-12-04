"""Vercel Queues 异步导入：发布任务 + push 回调消费者。

未配置 Vercel Queues 时，API 会退化为本地后台任务（仅适合本地开发）。
"""

from pydantic import BaseModel
from vercel.queue import Message, subscribe, send

from . import rag, settings, state


class IngestPayload(BaseModel):
    doc_id: str
    filename: str = "document"
    chunk_size: int = 500
    chunk_overlap: int = 50


@subscribe(topic=settings.QUEUE_TOPIC)
async def handle_ingest(message: Message[IngestPayload]) -> None:
    payload = message.payload
    await rag.ingest_document(
        state.store,
        payload.doc_id,
        payload.filename,
        None,
        payload.chunk_size,
        payload.chunk_overlap,
    )


async def enqueue_ingest(
    doc_id: str, filename: str, chunk_size: int = 500, chunk_overlap: int = 50
) -> bool:
    """投递导入任务。成功返回 True；不可用时由调用方走本地后台任务。"""
    try:
        await send(
            settings.QUEUE_TOPIC,
            IngestPayload(
                doc_id=doc_id,
                filename=filename,
                chunk_size=chunk_size,
                chunk_overlap=chunk_overlap,
            ),
        )
        return True
    except Exception as exc:  # noqa: BLE001 - 本地无队列凭据时正常降级
        print(f"[queue] 投递失败，改用本地后台任务: {type(exc).__name__}: {exc}", flush=True)
        return False
