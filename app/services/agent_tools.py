"""Agent 工具层：MCP Server 与 OpenAI Function Calling 共用同一份实现。

设计原则：工具函数只做「参数解析 -> 调现有 service -> 返回可 JSON 序列化的 dict」，
不在这里重写检索/入库逻辑。这样 MCP 和 HTTP 两条入口的行为天然一致。
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import Chunk, Dataset, Document
from app.services import ingest, rag
from app.services.keyword_store import keyword_store
from app.services.retriever import retrieve

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 工具注册表：description + parameters 同时供 OpenAI tools 和 MCP inputSchema 使用
# ---------------------------------------------------------------------------

TOOLS: dict[str, dict[str, Any]] = {
    "list_datasets": {
        "description": "列出所有知识库，返回每个知识库的 ID、名称、描述、文档数和片段数。调用其他工具前可用它确定要操作哪个知识库。",
        "parameters": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    "search_knowledge": {
        "description": "在知识库里做混合检索（向量 + BM25，RRF 融合），返回最相关的原文片段及来源。这是回答知识库问题的首选工具。",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "要检索的问题或关键词"},
                "dataset_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "知识库 ID 列表。留空表示检索全部知识库；也可传 dataset_names 按名称指定。",
                },
                "dataset_names": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "知识库名称列表，按名称模糊匹配。dataset_ids 优先。",
                },
                "mode": {
                    "type": "string",
                    "enum": ["hybrid", "vector", "keyword"],
                    "description": "检索方式，默认 hybrid",
                },
                "top_k": {"type": "integer", "minimum": 1, "maximum": 20, "description": "返回条数，默认 5"},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    "ask_knowledge": {
        "description": "基于知识库直接回答一个问题。内部会先检索再调用大模型生成（未配置 Key 时退化为原文摘录），返回答案和引用来源。",
        "parameters": {
            "type": "object",
            "properties": {
                "question": {"type": "string", "description": "用户问题"},
                "dataset_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "知识库 ID 列表，留空表示全部",
                },
                "dataset_names": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "知识库名称列表，按名称模糊匹配",
                },
                "mode": {
                    "type": "string",
                    "enum": ["hybrid", "vector", "keyword"],
                    "description": "检索方式，默认 hybrid",
                },
                "top_k": {"type": "integer", "minimum": 1, "maximum": 20, "description": "检索条数，默认 5"},
            },
            "required": ["question"],
            "additionalProperties": False,
        },
    },
    "list_documents": {
        "description": "列出某个知识库下的所有文档及其处理状态和片段数。",
        "parameters": {
            "type": "object",
            "properties": {
                "dataset_id": {"type": "string", "description": "知识库 ID"},
                "dataset_name": {"type": "string", "description": "知识库名称（dataset_id 留空时按名称匹配）"},
            },
            "additionalProperties": False,
        },
    },
    "get_document_chunks": {
        "description": "读取某个文档切分后的原始片段全文，用于查看被索引的具体内容。",
        "parameters": {
            "type": "object",
            "properties": {
                "document_id": {"type": "string", "description": "文档 ID"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 200, "description": "最多返回多少段，默认 20"},
            },
            "required": ["document_id"],
            "additionalProperties": False,
        },
    },
    "create_dataset": {
        "description": "新建一个空知识库，返回新知识库的 ID。",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "知识库名称"},
                "description": {"type": "string", "description": "知识库介绍，可选"},
            },
            "required": ["name"],
            "additionalProperties": False,
        },
    },
    "add_text_document": {
        "description": "把一段纯文本作为文档写入知识库并立即切分、向量化、建立索引。适合让 Agent 把结论/资料沉淀进知识库。",
        "parameters": {
            "type": "object",
            "properties": {
                "dataset_id": {"type": "string", "description": "目标知识库 ID"},
                "dataset_name": {"type": "string", "description": "目标知识库名称（dataset_id 留空时按名称匹配）"},
                "name": {"type": "string", "description": "文档名称，例如 notes.md"},
                "content": {"type": "string", "description": "要写入的纯文本内容"},
            },
            "required": ["name", "content"],
            "additionalProperties": False,
        },
    },
    "delete_document": {
        "description": "删除一个文档及其全部片段。需要文档 ID，可先用 list_documents 获取。",
        "parameters": {
            "type": "object",
            "properties": {
                "document_id": {"type": "string", "description": "要删除的文档 ID"},
            },
            "required": ["document_id"],
            "additionalProperties": False,
        },
    },
}


def openai_tools() -> list[dict[str, Any]]:
    """OpenAI / 兼容 Function Calling 的 tools 数组。"""
    return [
        {
            "type": "function",
            "function": {
                "name": name,
                "description": spec["description"],
                "parameters": spec["parameters"],
            },
        }
        for name, spec in TOOLS.items()
    ]


def mcp_tools() -> list[dict[str, Any]]:
    """MCP list_tools 返回的工具描述。"""
    return [
        {"name": name, "description": spec["description"], "inputSchema": spec["parameters"]}
        for name, spec in TOOLS.items()
    ]


# ---------------------------------------------------------------------------
# 参数解析
# ---------------------------------------------------------------------------

def _dataset_row(db: Session, dataset_id: str = "", dataset_name: str = "") -> Dataset:
    if dataset_id:
        ds = db.get(Dataset, dataset_id)
        if ds is None:
            raise ValueError(f"知识库不存在: {dataset_id}")
        return ds
    if dataset_name:
        ds = db.scalar(select(Dataset).where(Dataset.name.like(f"%{dataset_name}%")).limit(1))
        if ds is None:
            raise ValueError(f"找不到名称包含「{dataset_name}」的知识库")
        return ds
    raise ValueError("请提供 dataset_id 或 dataset_name")


def _resolve_ids(
    db: Session,
    ids: list[str] | None = None,
    names: list[str] | None = None,
) -> list[str]:
    if ids:
        return [i for i in ids if db.get(Dataset, i) is not None]
    if names:
        result: list[str] = []
        for name in names:
            rows = db.scalars(select(Dataset).where(Dataset.name.like(f"%{name}%"))).all()
            result.extend(d.id for d in rows)
        if result:
            return list(dict.fromkeys(result))
    return list(db.scalars(select(Dataset.id)).all())


def _ds_out(db: Session, ds: Dataset) -> dict[str, Any]:
    docs = db.scalar(select(func.count()).select_from(Document).where(Document.dataset_id == ds.id)) or 0
    chunks = db.scalar(select(func.count()).select_from(Chunk).where(Chunk.dataset_id == ds.id)) or 0
    return {
        "id": ds.id,
        "name": ds.name,
        "description": ds.description,
        "document_count": docs,
        "chunk_count": chunks,
    }


# ---------------------------------------------------------------------------
# 工具实现
# ---------------------------------------------------------------------------

async def call_tool(name: str, arguments: dict[str, Any] | None, db: Session) -> dict[str, Any]:
    """执行一个工具，永远返回 dict，不往外抛异常（让 Agent 能自行纠错）。"""
    args = arguments or {}
    try:
        if name not in TOOLS:
            return {"ok": False, "error": f"未知工具: {name}"}
        return {"ok": True, "data": await _dispatch(name, args, db)}
    except Exception as e:  # noqa: BLE001
        logger.warning("agent tool %s 失败: %s", name, e, exc_info=True)
        return {"ok": False, "error": str(e)[:500]}


async def _dispatch(name: str, a: dict[str, Any], db: Session) -> Any:
    if name == "list_datasets":
        rows = db.scalars(select(Dataset).order_by(Dataset.created_at.desc())).all()
        return {"datasets": [_ds_out(db, d) for d in rows]}

    if name in ("search_knowledge", "ask_knowledge"):
        ids = _resolve_ids(db, a.get("dataset_ids"), a.get("dataset_names"))
        if not ids:
            return {"hits": [], "answer": "知识库中还没有数据", "latency_ms": 0}
        mode = a.get("mode") or "hybrid"
        top_k = int(a.get("top_k") or 5)
        if name == "search_knowledge":
            hits, latency = await retrieve(db, a["query"], ids, mode, top_k)
            return {
                "query": a["query"],
                "dataset_ids": ids,
                "mode": mode,
                "latency_ms": round(latency, 1),
                "hits": hits,
            }
        text, citations, latency = await rag.answer(db, a["question"], ids, mode, top_k)
        return {
            "answer": text,
            "citations": citations,
            "dataset_ids": ids,
            "latency_ms": latency,
        }

    if name == "list_documents":
        ds = _dataset_row(db, a.get("dataset_id", ""), a.get("dataset_name", ""))
        rows = db.scalars(
            select(Document).where(Document.dataset_id == ds.id).order_by(Document.created_at.desc())
        ).all()
        return {
            "dataset": {"id": ds.id, "name": ds.name},
            "documents": [
                {
                    "id": d.id,
                    "name": d.name,
                    "status": d.status,
                    "error": d.error,
                    "chunk_count": d.chunk_count,
                    "size": d.size,
                }
                for d in rows
            ],
        }

    if name == "get_document_chunks":
        doc = db.get(Document, a["document_id"])
        if doc is None:
            raise ValueError(f"文档不存在: {a['document_id']}")
        rows = db.scalars(
            select(Chunk)
            .where(Chunk.document_id == doc.id)
            .order_by(Chunk.seq)
            .limit(min(int(a.get("limit") or 20), 200))
        ).all()
        return {
            "document": {"id": doc.id, "name": doc.name, "chunk_count": doc.chunk_count},
            "chunks": [
                {"seq": c.seq, "content": c.content} for c in rows
            ],
        }

    if name == "create_dataset":
        name_value = str(a.get("name", "")).strip()
        if not name_value:
            raise ValueError("知识库名称不能为空")
        ds = Dataset(name=name_value, description=str(a.get("description") or ""))
        db.add(ds)
        db.commit()
        db.refresh(ds)
        return _ds_out(db, ds)

    if name == "add_text_document":
        ds = _dataset_row(db, a.get("dataset_id", ""), a.get("dataset_name", ""))
        content = str(a.get("content") or "").strip()
        if not content:
            raise ValueError("content 不能为空")
        doc_name = str(a.get("name") or "agent-note.md").strip()
        doc = Document(
            dataset_id=ds.id,
            name=doc_name,
            source_type="txt",
            size=len(content.encode("utf-8")),
            status="pending",
        )
        db.add(doc)
        db.flush()
        ingest.save_raw(doc, content.encode("utf-8"))
        db.commit()
        doc_id = doc.id
        await ingest.process_document(doc_id)  # 同步索引，Agent 立刻能检索到
        db.expire_all()
        fresh = db.get(Document, doc_id)
        return {
            "id": doc_id,
            "name": doc_name,
            "dataset_id": ds.id,
            "status": fresh.status if fresh else "unknown",
            "error": fresh.error if fresh else "",
            "chunk_count": fresh.chunk_count if fresh else 0,
        }

    if name == "delete_document":
        doc = db.get(Document, a["document_id"])
        if doc is None:
            raise ValueError(f"文档不存在: {a['document_id']}")
        ds_id = doc.dataset_id
        ingest.raw_path(doc).unlink(missing_ok=True)
        db.delete(doc)
        db.commit()
        try:
            keyword_store.invalidate(ds_id)
        except Exception:  # noqa: BLE001
            logger.warning("BM25 索引失效失败 dataset=%s", ds_id, exc_info=True)
        return {"deleted": True, "document_id": a["document_id"]}

    raise ValueError(f"工具 {name} 尚未实现")


async def call_tool_standalone(name: str, arguments: dict[str, Any] | None) -> dict[str, Any]:
    """给 MCP server 用：自己开一个 DB 会话。"""
    db = SessionLocal()
    try:
        return await call_tool(name, arguments, db)
    finally:
        db.close()
