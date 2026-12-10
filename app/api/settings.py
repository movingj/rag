"""运行时配置接口：配置大模型 Key、切换 embedding、探测连通性。

这里最容易被忽略的一点：换 embedding 模型会改变向量维度，
而 `chunks.embedding` 是固定维度的列。所以保存前必须先探测真实维度，
否则下一次入库会在数据库层炸掉。下面用「先试探、再落库」的顺序避免脏配置。
"""

from __future__ import annotations

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.config import settings
from app.database import engine, get_db
from app.models import AppSetting, Chunk, Document
from app.schemas import (
    ModelListOut,
    ModelListRequest,
    ProbeResult,
    ResetVectorsOut,
    SettingsOut,
    SettingsTestOut,
    SettingsTestRequest,
    SettingsUpdate,
)
from app.services import ingest, llm, runtime_config
from app.services.embedding import build_embedder, reset_embedder

router = APIRouter(prefix="/api/settings", tags=["settings"])

# 探测失败时（比如 key 填错了）用已知模型的维度兜底，避免把列改错
DIM_HINTS: dict[str, int] = {
    "text-embedding-3-small": 1536,
    "text-embedding-3-large": 3072,
    "text-embedding-ada-002": 1536,
    "bge-m3": 1024,
    "bge-large-zh": 1024,
    "bge-large-zh-v1.5": 1024,
    "nomic-embed-text": 768,
    "text2vec-large-chinese": 1024,
    "jina-embeddings-v2-base-zh": 768,
}


def _column_dim() -> int | None:
    sql = text(
        """
        SELECT format_type(a.atttypid, a.atttypmod)
        FROM pg_attribute a
        WHERE a.attrelid = 'chunks'::regclass
          AND a.attname = 'embedding'
          AND NOT a.attisdropped
        """
    )
    with engine.connect() as conn:
        raw = conn.execute(sql).scalar()
    if not raw or not raw.startswith("vector("):
        return None
    try:
        return int(raw[len("vector(") : -1])
    except ValueError:
        return None


def _chunk_count(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(Chunk)) or 0


def _recreate_chunks_table(dim: int) -> None:
    """按新维度重建 chunks 表。

    模型的 Vector 类型在 import 时就绑定了维度，这里显式替换，
    否则 create() 会按旧维度建表。
    """
    from pgvector.sqlalchemy import Vector

    with engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS chunks CASCADE"))
    Chunk.__table__.c.embedding.type = Vector(dim)
    Chunk.__table__.create(bind=engine)
    settings.embedding_dim = dim


async def _probe_dim() -> tuple[int | None, str]:
    """按当前配置实际调一次 embedding，返回 (维度, 说明)。"""
    try:
        embedder = build_embedder()
        vec = await embedder.embed(["维度探测"])
        return int(vec.shape[1]), embedder.name
    except Exception as e:  # noqa: BLE001
        hint = DIM_HINTS.get(settings.embedding_model)
        if hint:
            return hint, f"探测失败（{str(e)[:80]}），按已知模型推断为 {hint} 维"
        return None, f"探测失败：{str(e)[:160]}"


def _to_out(db: Session) -> SettingsOut:
    has_row = db.scalar(select(func.count()).select_from(AppSetting)) or 0
    return SettingsOut(
        api_base=settings.api_base,
        chat_model=settings.chat_model,
        embedding_provider=settings.embedding_provider,
        embedding_model=settings.embedding_model,
        embedding_api_base=settings.embedding_api_base,
        embedding_dim=settings.embedding_dim,
        temperature=settings.temperature,
        has_api_key=bool(settings.api_key),
        api_key_masked=runtime_config.mask_key(settings.api_key),
        has_embedding_api_key=bool(settings.embedding_api_key),
        embedding_api_key_masked=runtime_config.mask_key(settings.embedding_api_key),
        rerank_enabled=settings.rerank_enabled,
        rerank_provider=settings.rerank_provider,
        rerank_model=settings.rerank_model,
        rerank_api_base=settings.rerank_api_base,
        has_rerank_api_key=bool(settings.rerank_api_key),
        rerank_api_key_masked=runtime_config.mask_key(settings.rerank_api_key),
        llm_configured=llm.llm_configured(),
        source="db" if has_row else "env",
    )


@router.get("", response_model=SettingsOut)
def get_settings(db: Session = Depends(get_db)):
    return _to_out(db)


@router.put("", response_model=SettingsOut)
async def update_settings(payload: SettingsUpdate, db: Session = Depends(get_db)):
    updates = payload.model_dump(exclude_none=True)
    if not updates:
        return _to_out(db)

    embedding_changed = bool(
        {"embedding_provider", "embedding_model", "embedding_api_base", "embedding_api_key"}
        & updates.keys()
    )

    if not embedding_changed:
        runtime_config.apply_and_persist(db, updates)
        return _to_out(db)

    # 先把新配置挂到 settings 上试探，失败就整体还原，不留半套配置
    backup = {k: getattr(settings, k) for k in updates}
    for k, v in updates.items():
        setattr(settings, k, v)
    reset_embedder()

    try:
        dim, note = await _probe_dim()
    except Exception:  # 理论上 _probe_dim 自己吞了异常，兜底
        dim, note = None, "探测异常"

    current = _column_dim()
    if dim and current and dim != current:
        count = _chunk_count(db)
        if count > 0:
            for k, v in backup.items():
                setattr(settings, k, v)
            reset_embedder()
            raise HTTPException(
                409,
                f"新的 embedding 模型是 {dim} 维，当前向量列是 {current} 维，"
                f"且已有 {count} 个片段。请先调用「重建向量索引」再切换。",
            )
        _recreate_chunks_table(dim)

    runtime_config.apply_and_persist(db, updates)
    return _to_out(db)


def _clean(value: str | None) -> str | None:
    """前端传来的值统一去掉首尾空白与成对引号，避免测试和保存结果不一致。"""
    if value is None:
        return None
    v = value.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        v = v[1:-1].strip()
    return v


@router.post("/test", response_model=SettingsTestOut)
async def test_settings(payload: SettingsTestRequest | None = None):
    """按弹窗里当前填写的值实测 embedding / 重排 / 对话。

    关键点：**不读也不改全局 settings**，所有参数都是显式传入的局部变量。
    这样「改了地址先点测试」不会污染正在服务的进程，也不需要先保存再测。
    payload 为 None 时退化为「用已保存的配置测试」。
    """
    from app.services import rerank as rerank_svc
    from app.services.embedding import resolve_embedding_endpoint

    p = payload or SettingsTestRequest()

    chat_base = _clean(p.api_base) if p.api_base is not None else settings.api_base
    chat_key = _clean(p.api_key) if p.api_key is not None else settings.api_key
    chat_model = (
        _clean(p.chat_model) if p.chat_model is not None else settings.chat_model
    ) or settings.chat_model
    temperature = settings.temperature if p.temperature is None else p.temperature

    emb_provider = p.embedding_provider or settings.embedding_provider
    emb_model = _clean(p.embedding_model) or settings.embedding_model
    emb_base = _clean(p.embedding_api_base)
    emb_key = _clean(p.embedding_api_key)

    # 与 resolve_embedding_endpoint 同一套回退：留空则复用对话服务
    eff_emb_base = emb_base or chat_base
    eff_emb_key = emb_key or chat_key

    try:
        embedder = build_embedder(
            provider=emb_provider,
            base=eff_emb_base,
            key=eff_emb_key,
            model=emb_model,
        )
        vec = await embedder.embed(["连通性测试"])
        emb = ProbeResult(
            ok=True, detail=f"{embedder.name} · {vec.shape[1]} 维 · {eff_emb_base}"
        )
    except Exception as e:  # noqa: BLE001
        emb = ProbeResult(ok=False, detail=str(e)[:200])

    rerank_enabled = settings.rerank_enabled if p.rerank_enabled is None else p.rerank_enabled
    rerank_provider = p.rerank_provider or settings.rerank_provider
    rerank_model = _clean(p.rerank_model)
    rerank_base = _clean(p.rerank_api_base)
    rerank_key = _clean(p.rerank_api_key)

    try:
        ok, detail = await rerank_svc.probe(
            enabled=rerank_enabled,
            provider=rerank_provider,
            base=rerank_base,
            key=rerank_key,
            model=rerank_model if p.rerank_model is not None else settings.rerank_model,
            emb_base=emb_base,
            emb_key=emb_key,
            chat_base=chat_base,
            chat_key=chat_key,
        )
        rerank = ProbeResult(ok=ok, detail=detail)
    except Exception as e:  # noqa: BLE001
        rerank = ProbeResult(ok=False, detail=str(e)[:200])

    # 报告本次真正用到的地址，前端据此显示「测的是哪个」
    if rerank_enabled and rerank_provider.strip().lower() == "local":
        eff_rerank_base = "local"
    else:
        eff_rerank_base, _ = rerank_svc.resolve_endpoint_with(
            rerank_base,
            rerank_key,
            emb_base=emb_base,
            emb_key=emb_key,
            chat_base=chat_base,
            chat_key=chat_key,
        )

    if not chat_key:
        chat = ProbeResult(ok=False, detail="未配置 API Key")
    else:
        try:
            chunks: list[str] = []
            async for piece in llm.chat_stream(
                [{"role": "user", "content": "只回复两个字：正常"}],
                temperature=0 if temperature is None else temperature,
                max_tokens=16,
                base=chat_base,
                key=chat_key,
                model=chat_model,
            ):
                chunks.append(piece)
            reply = "".join(chunks).strip() or "（空响应）"
            chat = ProbeResult(ok=True, detail=f"{chat_model} · 回复「{reply[:20]}」")
        except Exception as e:  # noqa: BLE001
            chat = ProbeResult(ok=False, detail=str(e)[:200])

    return SettingsTestOut(
        embedding=emb,
        rerank=rerank,
        chat=chat,
        api_base=chat_base,
        embedding_api_base=eff_emb_base,
        rerank_api_base=eff_rerank_base,
    )


# 明显不是对话用途的模型不塞进对话模型下拉候选里
NON_CHAT_HINTS = (
    "embedding",
    "embed",
    "rerank",
    "tts",
    "whisper",
    "audio",
    "image",
    "dall-e",
    "moderation",
)


@router.post("/models", response_model=ModelListOut)
async def list_chat_models(payload: ModelListRequest | None = None):
    """拉取 OpenAI 兼容服务的模型列表，供对话模型选择用。

    用 POST 而不是 GET，是为了让未保存的 Key 放在 body 里而不是 URL 里。
    拉取失败不抛 500：前端只显示提示，仍允许手动输入模型名。
    """
    base = (payload.api_base if payload and payload.api_base else settings.api_base).strip()
    key = payload.api_key if payload and payload.api_key is not None else settings.api_key

    url = base.rstrip("/") + "/models"
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    try:
        async with httpx.AsyncClient(timeout=settings.request_timeout) as client:
            resp = await client.get(url, headers=headers)
    except httpx.HTTPError as e:
        return ModelListOut(ok=False, base=base, detail=f"请求失败: {str(e)[:200]}")

    if resp.status_code >= 400:
        return ModelListOut(
            ok=False,
            base=base,
            detail=f"接口返回 {resp.status_code}: {resp.text[:200]}",
        )

    try:
        obj = resp.json()
    except ValueError:
        return ModelListOut(ok=False, base=base, detail="响应不是合法 JSON")

    if isinstance(obj, list):
        raw = obj
    elif isinstance(obj, dict):
        raw = obj.get("data") or obj.get("models") or []
    else:
        raw = []

    models: list[str] = []
    for item in raw:
        if isinstance(item, str):
            model_id = item
        elif isinstance(item, dict):
            model_id = item.get("id") or item.get("name")
        else:
            continue
        if not isinstance(model_id, str) or not model_id.strip():
            continue
        model_id = model_id.strip()
        if model_id not in models:
            models.append(model_id)

    chat_models = [
        m
        for m in models
        if not any(hint in m.lower() for hint in NON_CHAT_HINTS)
    ]
    # 过滤后为空说明服务商只返回了非对话模型，保留原列表让用户自己判断
    if chat_models:
        models = chat_models

    return ModelListOut(
        ok=True,
        models=models,
        base=base,
        detail=f"共 {len(models)} 个模型 · {base}",
    )


@router.post("/reset-vectors", response_model=ResetVectorsOut)
async def reset_vectors(background: BackgroundTasks, db: Session = Depends(get_db)):
    """按当前 embedding 维度重建向量表，并重新索引全部文档。

    只删向量，不删 documents 记录——原始文件还在 data/uploads 里，
    所以可以直接重跑入库流水线，用户不用重新上传。
    """
    dim, note = await _probe_dim()
    if not dim:
        raise HTTPException(400, f"无法确定 embedding 维度：{note}")

    _recreate_chunks_table(dim)

    docs = db.scalars(select(Document)).all()
    reindexable = 0
    for doc in docs:
        doc.chunk_count = 0
        doc.error = ""
        if ingest.raw_path(doc).exists():
            doc.status = "pending"
            reindexable += 1
        else:
            doc.status = "error"
            doc.error = "原始文件已丢失，需要重新上传"
    db.commit()

    for doc in docs:
        if doc.status == "pending":
            if settings.vercel:
                # Serverless 下不依赖 BackgroundTasks，否则响应后可能直接冻结
                await ingest.process_document(doc.id)
            else:
                background.add_task(ingest.process_document, doc.id)

    return ResetVectorsOut(reindexed_documents=reindexable, embedding_dim=dim)
