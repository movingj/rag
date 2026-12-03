import json
import os
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from . import ark_client
from .chunking import chunk_text
from .parsers import parse_document_async
from .rag import VectorStore, answer
from .tasks import import_manager


def is_serverless() -> bool:
    """是否运行在 Serverless 平台（Vercel / AWS Lambda 等）。

    Serverless 的关键约束：只读文件系统（仅 /tmp 可写）、实例随时被回收、
    请求结束后后台任务不再获得 CPU。存储与上传路径都要据此适配。
    """
    return bool(os.getenv("VERCEL") or os.getenv("AWS_LAMBDA_FUNCTION_NAME"))


def create_store():
    """按环境变量选择向量存储后端，并为 Serverless 做安全降级。

    优先级：
    1. VECTOR_BACKEND 显式指定（milvus / memory）
    2. 配置了 RAG_MILVUS_URI → milvus
    3. Serverless 环境且未配置远程 Milvus → memory（嵌入式库无法运行）
    4. 其他（本地/容器）→ milvus（milvus-lite 落盘）
    """
    backend = (os.getenv("VECTOR_BACKEND") or "").strip().lower()
    uri = (os.getenv("RAG_MILVUS_URI") or "").strip()

    if not backend:
        if uri:
            backend = "milvus"
        else:
            backend = "memory" if is_serverless() else "milvus"

    if backend == "milvus":
        from .milvus_store import MilvusStore

        try:
            return MilvusStore()
        except RuntimeError as exc:
            # Serverless 上不因为存储配置缺失就整站起不来：降级为内存库并大声告警，
            # 让 /healthz 能明确告知「数据不持久」，而不是给一个看不懂的 500。
            if not is_serverless():
                raise
            print(f"[store] 向量库初始化失败，降级为内存后端（数据不持久）: {exc}", flush=True)
            return VectorStore()

    return VectorStore()


store = create_store()


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    if ark_client._chat_client is not None:
        await ark_client._chat_client.aclose()
    if ark_client._embedding_client is not None:
        await ark_client._embedding_client.aclose()


app = FastAPI(title="RAG Demo (Volcengine Ark)", lifespan=lifespan)

# 允许前端跨域调用（同源部署时该配置不生效，前后端分离部署时按需收紧 CORS_ORIGINS）
_origins = [o.strip() for o in (os.getenv("CORS_ORIGINS") or "*").split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins or ["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)



class IngestRequest(BaseModel):
    texts: list[str] = Field(min_length=1)
    metadatas: list[dict] | None = None
    chunk: bool = False
    chunk_size: int = Field(default=500, ge=50, le=8000)
    chunk_overlap: int = Field(default=50, ge=0, le=1000)


class QueryRequest(BaseModel):
    question: str
    top_k: int = 3


@app.post("/ingest")
async def ingest(req: IngestRequest):
    texts = req.texts
    if req.chunk:
        if req.chunk_overlap >= req.chunk_size:
            raise HTTPException(status_code=422, detail="chunk_overlap 必须小于 chunk_size")
        texts = [
            piece
            for text in req.texts
            for piece in chunk_text(text, req.chunk_size, req.chunk_overlap)
        ]
        if not texts:
            raise HTTPException(status_code=422, detail="切分后无有效内容")
    try:
        ids = await store.add(texts, req.metadatas if not req.chunk else None)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"embedding failed: {exc}")
    return {"ids": ids, "chunks": len(ids), "total_docs": store.count()}


@app.post("/ingest/file")
async def ingest_file(
    file: UploadFile = File(...),
    chunk: bool = Form(True),
    chunk_size: int = Form(500),
    chunk_overlap: int = Form(50),
):
    data = await file.read()
    if not data:
        raise HTTPException(status_code=422, detail="文件为空")
    if len(data) > 50 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="文件超过 50MB 限制")
    try:
        text = await parse_document_async(file.filename or "unknown", data)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"文档解析失败: {exc}")
    if not text.strip():
        raise HTTPException(status_code=422, detail="未从文档中解析出文本内容（OCR 也未识别到文字，请检查文件质量）")

    texts = [text]
    if chunk:
        if chunk_overlap >= chunk_size:
            raise HTTPException(status_code=422, detail="chunk_overlap 必须小于 chunk_size")
        texts = chunk_text(text, chunk_size, chunk_overlap)
    try:
        ids = await store.add(texts)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"embedding failed: {exc}")
    return {
        "filename": file.filename,
        "parsed_chars": len(text),
        "chunks": len(ids),
        "ids": ids,
        "total_docs": store.count(),
    }


async def _run_import(task_id: str, data: bytes, filename: str, chunk: bool, chunk_size: int, chunk_overlap: int):
    task = import_manager.get(task_id)
    task.stage = "parsing"
    text = await parse_document_async(filename, data)
    if not text.strip():
        raise ValueError("未从文档中解析出文本内容（OCR 也未识别到文字，请检查文件质量）")
    task.parsed_chars = len(text)

    texts = [text]
    if chunk:
        texts = chunk_text(text, chunk_size, chunk_overlap)

    task.stage = "embedding"
    ids = await store.add(texts)
    task.stage = "done"
    task.chunks = len(ids)


@app.post("/imports")
async def create_import(
    file: UploadFile = File(...),
    chunk: bool = Form(True),
    chunk_size: int = Form(500),
    chunk_overlap: int = Form(50),
):
    data = await file.read()
    if not data:
        raise HTTPException(status_code=422, detail="文件为空")
    if len(data) > 50 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="文件超过 50MB 限制")
    if chunk and chunk_overlap >= chunk_size:
        raise HTTPException(status_code=422, detail="chunk_overlap 必须小于 chunk_size")

    task = import_manager.create(file.filename or "unknown", len(data))
    runner = lambda tid: _run_import(tid, data, file.filename or "unknown", chunk, chunk_size, chunk_overlap)
    if is_serverless():
        # Serverless 无法在响应后继续跑后台任务，改为请求内同步完成
        await import_manager.run_inline(task.id, runner)
    else:
        import_manager.start(task.id, runner)
    return task.to_dict()


# 分片上传落盘目录。本地/容器默认 backend/uploads（可挂卷持久化）；
# Serverless 平台只有 /tmp 可写且实例间不共享，因此切换到临时目录。
def _resolve_upload_dir() -> Path:
    override = os.getenv("RAG_UPLOAD_DIR")
    if override:
        return Path(override)
    if is_serverless():
        return Path(tempfile.gettempdir()) / "rag-uploads"
    return Path(__file__).resolve().parent.parent / "uploads"


_UPLOAD_DIR = _resolve_upload_dir()


def _chunk_params(chunk: bool, chunk_size: int, chunk_overlap: int):
    if chunk and chunk_overlap >= chunk_size:
        raise HTTPException(status_code=422, detail="chunk_overlap 必须小于 chunk_size")
    return chunk, chunk_size, chunk_overlap


@app.post("/imports/upload-chunk")
async def upload_import_chunk(
    file: UploadFile = File(...),
    task_id: str = Form(...),
    chunk_index: int = Form(0),
    total_chunks: int = Form(1),
    filename: str = Form(""),
):
    """接收一个文件分片，落盘到 uploads/{task_id}/，返回已接收进度。

    前端按 512KB 切片顺序上传，最后一个分片或显式调用 complete 后合并入库。
    """
    if total_chunks < 1 or chunk_index < 0 or chunk_index >= total_chunks:
        raise HTTPException(status_code=422, detail="分片序号非法")

    task_dir = _UPLOAD_DIR / task_id
    task_dir.mkdir(parents=True, exist_ok=True)

    # 首个分片记录文件名
    if chunk_index == 0 and filename:
        (task_dir / "meta.json").write_text(
            json.dumps({"filename": filename, "total_chunks": total_chunks}, ensure_ascii=False),
            encoding="utf-8",
        )

    data = await file.read()
    (task_dir / f"{chunk_index:05d}.part").write_bytes(data)

    received = len(list(task_dir.glob("*.part")))
    return {
        "task_id": task_id,
        "received": received,
        "total": total_chunks,
        "is_last": chunk_index == total_chunks - 1,
    }


@app.post("/imports/{task_id}/complete")
async def complete_chunked_import(
    task_id: str,
    chunk: bool = Form(True),
    chunk_size: int = Form(500),
    chunk_overlap: int = Form(50),
):
    """合并已上传的分片，创建导入任务并异步执行解析与向量化。"""
    task_dir = _UPLOAD_DIR / task_id
    parts = sorted(task_dir.glob("*.part"))
    if not parts:
        raise HTTPException(status_code=404, detail="未找到已上传的分片，请重新上传")

    chunk, chunk_size, chunk_overlap = _chunk_params(chunk, chunk_size, chunk_overlap)

    meta_path = task_dir / "meta.json"
    filename = "unknown"
    if meta_path.is_file():
        filename = json.loads(meta_path.read_text(encoding="utf-8")).get("filename", "unknown")

    data = b"".join(p.read_bytes() for p in parts)
    if not data:
        raise HTTPException(status_code=422, detail="合并后文件为空")
    if len(data) > 50 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="文件超过 50MB 限制")

    task = import_manager.create(filename or "unknown", len(data))
    runner = lambda tid: _run_import(tid, data, filename or "unknown", chunk, chunk_size, chunk_overlap)

    # 清理分片目录，腾出空间（先清理，避免同步执行期间占用磁盘）
    for p in parts:
        p.unlink()
    meta_path.unlink(missing_ok=True)
    try:
        task_dir.rmdir()
    except OSError:
        pass

    if is_serverless():
        await import_manager.run_inline(task.id, runner)
    else:
        import_manager.start(task.id, runner)

    return task.to_dict()


@app.get("/imports")
async def list_imports():
    return {"tasks": import_manager.list()}


@app.get("/imports/{task_id}")
async def get_import(task_id: str):
    task = import_manager.get(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    return task.to_dict()


@app.post("/imports/{task_id}/cancel")
async def cancel_import(task_id: str):
    result = import_manager.cancel(task_id)
    if result == "not_found":
        raise HTTPException(status_code=404, detail="任务不存在")
    if result == "not_cancellable":
        raise HTTPException(status_code=409, detail="任务已结束，无法取消")
    return {"cancelled": task_id}


@app.get("/documents")
async def documents(limit: int = 100, offset: int = 0):
    return {"documents": await store.list_documents(limit=limit, offset=offset), "total": store.count()}


@app.delete("/documents/{doc_id}")
async def delete_document(doc_id: str):
    deleted = await store.delete(doc_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"文档不存在: {doc_id}")
    return {"deleted": doc_id, "total_docs": store.count()}


@app.post("/query")
async def query(req: QueryRequest):
    try:
        return await answer(store, req.question, req.top_k)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"query failed: {exc}")


@app.get("/retrieve")
async def retrieve(q: str, top_k: int = 3):
    try:
        return {"hits": await store.search(q, top_k=top_k)}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"retrieve failed: {exc}")


@app.get("/stats")
async def stats():
    return {"documents": store.count()}


@app.get("/healthz")
async def healthz():
    """健康检查：同时暴露存储后端，便于判断数据是否会持久化。"""
    return {
        "status": "ok",
        "vector_backend": getattr(store, "backend_name", "unknown"),
        "persistent": getattr(store, "is_persistent", False),
        "serverless": is_serverless(),
    }


# ---------------------------------------------------------------------- #
#  大模型 API 配置读写（config.json）
# ---------------------------------------------------------------------- #
class ApiSection(BaseModel):
    base_url: str = ""
    api_key: str = ""
    model: str = ""
    rpm: float | None = None
    tpm: float | None = None


class ApiConfigPayload(BaseModel):
    chat: ApiSection
    embedding: ApiSection


def _mask_key(key: str) -> str:
    """API Key 掩码显示：前 4 + **** + 后 4，避免明文暴露。"""
    if not key:
        return ""
    if len(key) <= 8:
        return "*" * len(key)
    return f"{key[:4]}****{key[-4:]}"


def _read_config_file() -> dict:
    try:
        return json.loads(ark_client._CONFIG_PATH.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}


def _config_view(raw: dict) -> dict:
    def section(name: str) -> dict:
        sec = raw.get(name, {}) if isinstance(raw, dict) else {}
        return {
            "base_url": sec.get("base_url", ""),
            "api_key": _mask_key(sec.get("api_key", "")),
            "model": sec.get("model", ""),
            "rpm": sec.get("rpm"),
            "tpm": sec.get("tpm"),
        }

    return {"chat": section("chat"), "embedding": section("embedding")}


def _clean_num(v: float | None) -> float | int | None:
    """整数值的浮点数转为 int，让 config.json 更干净（3.0 → 3）。"""
    if v is None:
        return None
    return int(v) if float(v).is_integer() else v


@app.get("/config")
async def get_config():
    """读取当前大模型 API 配置（api_key 以掩码返回）。"""
    return _config_view(_read_config_file())


@app.put("/config")
async def update_config(payload: ApiConfigPayload):
    """保存大模型 API 配置到 config.json 并热重载，无需重启服务。

    api_key 留空或回传掩码（含 ****）时沿用原值，便于前端掩码展示后直接保存。
    """
    raw = _read_config_file()

    def merge(name: str, new: ApiSection, old: dict) -> dict:
        new_key = (new.api_key or "").strip()
        if not new_key or "****" in new_key:
            new_key = old.get("api_key", "")
        sec = {
            "base_url": (new.base_url or "").strip(),
            "api_key": new_key,
            "model": (new.model or "").strip(),
        }
        if new.rpm is not None:
            sec["rpm"] = _clean_num(new.rpm)
        if new.tpm is not None:
            sec["tpm"] = _clean_num(new.tpm)
        return sec

    merged = {
        "chat": merge("chat", payload.chat, raw.get("chat", {}) if isinstance(raw, dict) else {}),
        "embedding": merge("embedding", payload.embedding, raw.get("embedding", {}) if isinstance(raw, dict) else {}),
    }

    try:
        ark_client._CONFIG_PATH.write_text(
            json.dumps(merged, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    except OSError as exc:
        # Vercel 等平台的代码目录是只读的，config.json 无法落盘。
        raise HTTPException(
            status_code=409,
            detail=(
                "当前部署环境为只读文件系统，无法写入 config.json。"
                "请改用环境变量配置：ARK_CHAT_BASE_URL / ARK_CHAT_API_KEY / ARK_CHAT_MODEL "
                "与 ARK_EMBEDDING_BASE_URL / ARK_EMBEDDING_API_KEY / ARK_EMBEDDING_MODEL。"
                f"（{type(exc).__name__}: {exc}）"
            ),
        ) from exc

    await ark_client.reload_config()
    return {"status": "saved", "config": _config_view(merged)}


class ConfigTestPayload(BaseModel):
    section: str  # "chat" | "embedding"
    base_url: str
    api_key: str = ""  # 留空或掩码（含****）时沿用 config.json 中的原 key
    model: str


@app.post("/config/test")
async def test_config(payload: ConfigTestPayload):
    """对表单当前填写的配置发一个最小真实请求，验证连通性。

    - chat：调用 /chat/completions（小 max_tokens 控制开销）
    - embedding：调用 /embeddings（单条短文本）
    api_key 掩码/留空时自动沿用磁盘原 key，无需重新输入即可测试。
    """
    if payload.section not in ("chat", "embedding"):
        raise HTTPException(status_code=422, detail="section 仅支持 chat / embedding")

    base_url = (payload.base_url or "").strip()
    model = (payload.model or "").strip()
    if not base_url or not model:
        raise HTTPException(status_code=422, detail="base_url 和 model 不能为空")

    api_key = (payload.api_key or "").strip()
    if not api_key or "****" in api_key:
        raw = _read_config_file()
        old = raw.get(payload.section, {}) if isinstance(raw, dict) else {}
        api_key = old.get("api_key", "")

    if payload.section == "chat":
        path = "/chat/completions"
        body = {"model": model, "messages": [{"role": "user", "content": "ping"}], "max_tokens": 16}
    else:
        path = "/embeddings"
        body = {"model": model, "input": ["连接测试"]}

    try:
        async with httpx.AsyncClient(
            base_url=base_url,
            headers={"Authorization": f"Bearer {api_key}"} if api_key else {},
            timeout=httpx.Timeout(30.0),
        ) as client:
            resp = await client.post(path, json=body)
    except httpx.HTTPError as exc:
        return {"ok": False, "status_code": None, "message": f"网络错误：{type(exc).__name__}: {str(exc)[:200]}"}

    if resp.status_code < 400:
        return {"ok": True, "status_code": resp.status_code, "message": "连接成功，服务可用"}
    return {"ok": False, "status_code": resp.status_code, "message": f"HTTP {resp.status_code}: {resp.text[:280]}"}
