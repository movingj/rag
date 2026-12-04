"""本地 Embedding 服务：BAAI/bge-small-zh-v1.5，OpenAI 兼容 /v1/embeddings。

只用于本地开发/演示。Vercel 部署仍建议使用托管 Embedding API。
"""

from __future__ import annotations

import asyncio
import math
import os
import secrets
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

MODEL_NAME = os.getenv("EMBEDDING_MODEL", "BAAI/bge-small-zh-v1.5")
EXPECTED_DIM = int(os.getenv("EMBEDDING_DIM", "512"))
DEVICE = os.getenv("EMBEDDING_DEVICE") or None
BATCH_SIZE = int(os.getenv("EMBEDDING_BATCH_SIZE", "32"))
# 请求参数上限，避免单次请求把内存/显存打满
MAX_BATCH = int(os.getenv("EMBEDDING_MAX_BATCH", "128"))
MAX_CHARS = int(os.getenv("EMBEDDING_MAX_CHARS", "8000"))
ALLOWED_INPUT_TYPES = {None, "query", "document"}
QUERY_INSTRUCTION = os.getenv(
    "EMBEDDING_QUERY_INSTRUCTION", "为这个句子生成表示以用于检索相关文章："
)

# 鉴权：与后端的 ARK_EMBEDDING_API_KEY 保持一致。
# 为空时不校验（仅建议本机 127.0.0.1 直连时使用，公网暴露必须设置）。
API_KEY = (
    os.getenv("EMBEDDING_API_KEY") or os.getenv("ARK_EMBEDDING_API_KEY") or ""
).strip()
# 健康检查和接口文档不需要鉴权，方便监控与调试
PUBLIC_PATHS = {"/healthz", "/docs", "/redoc", "/openapi.json"}

_model = None
_dim = EXPECTED_DIM


def _load_model() -> None:
    global _model, _dim
    try:
        from sentence_transformers import SentenceTransformer
    except ImportError as exc:  # pragma: no cover - 安装问题只在运行环境出现
        raise RuntimeError(
            "缺少 sentence-transformers，请先执行：pip install -r embedding/requirements.txt"
        ) from exc

    _model = SentenceTransformer(MODEL_NAME, device=DEVICE)
    dim_fn = getattr(_model, "get_embedding_dimension", None) or _model.get_sentence_embedding_dimension
    actual_dim = int(dim_fn() or 0)
    if actual_dim != EXPECTED_DIM:
        raise RuntimeError(
            f"模型维度不匹配：{MODEL_NAME} 输出 {actual_dim} 维，"
            f"但 EMBEDDING_DIM={EXPECTED_DIM}。请改成 {actual_dim}。"
        )
    _dim = actual_dim


def _encode(texts: list[str], input_type: str | None) -> list[list[float]]:
    assert _model is not None, "模型尚未加载"
    prepared = texts
    if input_type == "query" and QUERY_INSTRUCTION:
        prepared = [QUERY_INSTRUCTION + text for text in texts]

    vectors = _model.encode(
        prepared,
        batch_size=BATCH_SIZE,
        normalize_embeddings=True,
        convert_to_numpy=True,
        show_progress_bar=False,
    )
    return [[float(x) for x in vector] for vector in vectors]


def _rough_tokens(text: str) -> int:
    return max(1, math.ceil(len(text) / 1.6))


@asynccontextmanager
async def lifespan(_: FastAPI):
    if API_KEY:
        print("[auth] 已启用 Bearer 鉴权", flush=True)
    else:
        print("[auth] 未设置 EMBEDDING_API_KEY，接口无鉴权（仅建议本机使用）", flush=True)
    await asyncio.to_thread(_load_model)
    yield


app = FastAPI(title="Local BGE Embedding", lifespan=lifespan)


@app.middleware("http")
async def require_api_key(request: Request, call_next):
    """除健康检查与文档外，校验 Authorization: Bearer <key>。"""
    if not API_KEY or request.url.path in PUBLIC_PATHS:
        return await call_next(request)

    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not secrets.compare_digest(
        token.strip().encode("utf-8"), API_KEY.encode("utf-8")
    ):
        return JSONResponse(
            {"error": {"message": "invalid api key", "type": "unauthorized"}},
            status_code=401,
            headers={"WWW-Authenticate": "Bearer"},
        )
    return await call_next(request)


class EmbeddingRequest(BaseModel):
    input: str | list[str]
    model: str | None = None
    input_type: str | None = None
    output_dimension: int | None = None
    encoding_format: str | None = None


@app.get("/healthz")
async def healthz() -> dict:
    return {
        "status": "ok",
        "model": MODEL_NAME,
        "dim": _dim,
        "device": DEVICE or "auto",
        "query_instruction_enabled": bool(QUERY_INSTRUCTION),
    }


@app.post("/v1/embeddings")
@app.post("/embeddings")
async def embeddings(payload: EmbeddingRequest) -> dict:
    if payload.encoding_format:
        raise HTTPException(status_code=400, detail="本地服务暂不支持 encoding_format=base64")
    if payload.output_dimension not in (None, EXPECTED_DIM):
        raise HTTPException(
            status_code=400,
            detail=f"output_dimension 必须是 {EXPECTED_DIM} 或省略",
        )

    if payload.input_type not in ALLOWED_INPUT_TYPES:
        raise HTTPException(
            status_code=400,
            detail="input_type 只能是 query / document 或省略",
        )

    texts = [payload.input] if isinstance(payload.input, str) else list(payload.input)
    if not texts:
        return {
            "object": "list",
            "data": [],
            "model": MODEL_NAME,
            "usage": {"total_tokens": 0},
        }

    if len(texts) > MAX_BATCH:
        raise HTTPException(
            status_code=400,
            detail=f"单次最多 {MAX_BATCH} 条文本，当前 {len(texts)} 条",
        )
    if any(not text or not text.strip() for text in texts):
        raise HTTPException(status_code=400, detail="input 不能包含空字符串或纯空白")
    longest = max(len(text) for text in texts)
    if longest > MAX_CHARS:
        raise HTTPException(
            status_code=400,
            detail=f"单条文本不能超过 {MAX_CHARS} 字符，当前最长 {longest}",
        )

    vectors = await asyncio.to_thread(_encode, texts, payload.input_type)
    return {
        "object": "list",
        "data": [
            {"object": "embedding", "index": index, "embedding": vector}
            for index, vector in enumerate(vectors)
        ],
        "model": MODEL_NAME,
        "usage": {"total_tokens": sum(_rough_tokens(text) for text in texts)},
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "server:app",
        host=os.getenv("EMBEDDING_HOST", "127.0.0.1"),
        port=int(os.getenv("EMBEDDING_PORT", "8081")),
        log_level="info",
    )
