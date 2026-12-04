"""RAG 演示后端：FastAPI 路由。容器运行时监听 PORT（默认 80）。"""

import asyncio
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from starlette.middleware.base import BaseHTTPMiddleware
from vercel.queue import accept_and_handle

from . import ark_client, parsers, queue_tasks, rag, settings, state


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    await ark_client.aclose()


app = FastAPI(title="RAG Demo", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


class StripApiPrefixMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        path = request.scope.get("path", "/")
        if path.startswith("/api/"):
            request.scope["path"] = path[4:]
            request.scope["raw_path"] = path[4:].encode("utf-8")
        elif path in ("/api", "/api/"):
            request.scope["path"] = "/"
            request.scope["raw_path"] = b"/"
        return await call_next(request)


app.add_middleware(StripApiPrefixMiddleware)


class IngestRequest(BaseModel):
    texts: list[str] = Field(min_length=1)


class QueryRequest(BaseModel):
    question: str
    top_k: int = 3


def _reason(exc: Exception) -> str:
    """httpx 的超时类异常 str() 为空，退化为类型名，避免前端只看到空错误。"""
    return str(exc) or type(exc).__name__


def _check_size(data: bytes) -> None:
    if not data:
        raise HTTPException(status_code=422, detail="文件为空")
    if len(data) > settings.MAX_FILE_BYTES:
        raise HTTPException(status_code=413, detail="文件超过 4MB 限制")


@app.get("/healthz")
async def healthz():
    def url_ok(url: str) -> bool:
        return url.startswith(("http://", "https://"))

    return {
        "status": "ok",
        "store": type(state.store).__name__,
        "ocr": parsers.ocr_available(),
        # 只暴露布尔状态，不回显地址，便于部署后快速定位环境变量是否生效
        "config": {
            "chat_base_url": url_ok(settings.CHAT_BASE_URL),
            "embedding_base_url": url_ok(settings.EMBEDDING_BASE_URL),
            "embedding_dim": settings.EMBEDDING_DIM,
            "ingest_mode": settings.INGEST_MODE,
        },
    }


@app.post("/ingest")
async def ingest(req: IngestRequest):
    try:
        doc_id, count = await rag.ingest_texts(state.store, req.texts)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"embedding failed: {_reason(exc)}") from exc
    return {"id": doc_id, "chunks": count, "total_docs": state.store.count_documents()}


@app.post("/ingest/file")
async def ingest_file(
    file: UploadFile = File(...),
    chunk_size: int = Form(500),
    chunk_overlap: int = Form(50),
):
    """同步入库，适合小文件；大文件请用 /imports。"""
    data = await file.read()
    _check_size(data)
    doc_id = uuid.uuid4().hex[:16]
    try:
        count = await rag.ingest_document(
            state.store, doc_id, file.filename or "document", data, chunk_size, chunk_overlap
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        state.store.update_document(doc_id, "failed", 0, str(exc))
        raise HTTPException(status_code=502, detail=f"导入失败: {_reason(exc)}") from exc
    return {
        "id": doc_id,
        "chunks": count,
        "total_docs": state.store.count_documents(),
    }


async def _local_ingest(doc_id: str, filename: str, data: bytes, chunk_size: int, overlap: int):
    """本地开发无队列时的后台任务（仅用于本地；容器响应结束后可能被冻结）。"""
    try:
        await rag.ingest_document(state.store, doc_id, filename, None, chunk_size, overlap)
    except Exception as exc:  # noqa: BLE001
        state.store.update_document(doc_id, "failed", 0, str(exc))


@app.post("/imports")
async def create_import(
    file: UploadFile = File(...),
    chunk_size: int = Form(500),
    chunk_overlap: int = Form(50),
):
    """异步导入：文件先落库，再按 INGEST_MODE 决定处理方式。

    - queue：投递 Vercel Queues，立即返回任务 ID（需要函数消费者）
    - inline：请求内完成解析与向量化（容器运行时用这个）
    """
    data = await file.read()
    _check_size(data)
    doc_id = uuid.uuid4().hex[:16]
    filename = file.filename or "document"
    state.store.create_document(doc_id, filename, len(data), data)

    if settings.INGEST_MODE == "inline":
        # 容器运行时的 Vercel Queues 消费者是「函数」，不会向容器推消息；
        # 直接在请求内处理，避免文档永远停在 pending。
        try:
            count = await rag.ingest_document(
                state.store, doc_id, filename, data, chunk_size, chunk_overlap
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            state.store.update_document(doc_id, "failed", 0, str(exc))
            raise HTTPException(status_code=502, detail=f"导入失败: {_reason(exc)}") from exc
        return {
            "task_id": doc_id,
            "status": "ready",
            "queued": False,
            "chunks": count,
            "mode": "inline",
        }

    queued = await queue_tasks.enqueue_ingest(doc_id, filename, chunk_size, chunk_overlap)
    if not queued:
        asyncio.create_task(_local_ingest(doc_id, filename, data, chunk_size, chunk_overlap))

    return {"task_id": doc_id, "status": "pending", "queued": queued, "mode": "queue"}


@app.get("/imports/{task_id}")
async def get_import(task_id: str):
    docs = [d for d in state.store.list_documents(limit=1000) if d["id"] == task_id]
    if not docs:
        raise HTTPException(status_code=404, detail="任务不存在")
    return docs[0]


@app.post("/queue/ingest")
@app.post("/api/queue/ingest")
async def queue_ingest_callback(request: Request):
    """Vercel Queues push 回调；由 pyproject.toml 注册的 subscriber 处理。"""
    body = await request.body()
    await accept_and_handle(body, request.headers, lease_duration=300)
    return {"ok": True}


@app.post("/query")
async def query(req: QueryRequest):
    try:
        return await rag.answer(state.store, req.question, req.top_k)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"query failed: {_reason(exc)}") from exc


@app.get("/retrieve")
async def retrieve(q: str, top_k: int = 3):
    try:
        return {"hits": await rag.retrieve(state.store, q, top_k)}
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"retrieve failed: {_reason(exc)}") from exc


@app.get("/documents")
async def documents(limit: int = 100, offset: int = 0):
    return {"documents": state.store.list_documents(limit, offset), "total": state.store.count_documents()}


@app.delete("/documents/{doc_id}")
async def delete_document(doc_id: str):
    if not state.store.delete_document(doc_id):
        raise HTTPException(status_code=404, detail="文档不存在")
    return {"deleted": doc_id, "total_docs": state.store.count_documents()}


@app.get("/stats")
async def stats():
    return {
        "documents": state.store.count_documents(),
        "chunks": state.store.count_chunks(),
        "ocr": parsers.ocr_available(),
    }
