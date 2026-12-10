"""请求 / 响应模型。"""

from datetime import datetime

from pydantic import BaseModel, Field


# ---------- Dataset ----------
class DatasetCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    description: str = ""


class DatasetUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = None


class DatasetOut(BaseModel):
    id: str
    name: str
    description: str
    embedding_model: str
    document_count: int = 0
    chunk_count: int = 0
    created_at: datetime

    model_config = {"from_attributes": True}


# ---------- Document ----------
class DocumentOut(BaseModel):
    id: str
    dataset_id: str
    name: str
    source_type: str
    size: int
    status: str
    error: str
    chunk_count: int
    created_at: datetime

    model_config = {"from_attributes": True}


# ---------- Chunk ----------
class ChunkOut(BaseModel):
    id: str
    document_id: str
    document_name: str = ""
    seq: int
    content: str


# ---------- Retrieval ----------
class SearchRequest(BaseModel):
    query: str = Field(min_length=1)
    dataset_ids: list[str] = Field(default_factory=list)
    mode: str | None = None  # vector | keyword | hybrid
    top_k: int = 5


class Hit(BaseModel):
    chunk_id: str
    document_id: str
    document_name: str
    seq: int
    content: str
    score: float
    source: str = ""  # vector / keyword / hybrid


class SearchResponse(BaseModel):
    query: str
    mode: str
    hits: list[Hit]
    latency_ms: float


# ---------- Chat ----------
class ChatRequest(BaseModel):
    question: str = Field(min_length=1)
    dataset_ids: list[str] = Field(default_factory=list)
    conversation_id: str | None = None
    mode: str | None = None
    top_k: int = 5
    stream: bool = True
    with_citations: bool = True


class Citation(BaseModel):
    index: int
    chunk_id: str
    document_name: str
    score: float
    snippet: str


class ChatResponse(BaseModel):
    answer: str
    citations: list[Citation]
    conversation_id: str
    latency_ms: float


# ---------- Settings ----------
class SettingsOut(BaseModel):
    api_base: str
    chat_model: str
    embedding_provider: str
    embedding_model: str
    embedding_api_base: str
    embedding_dim: int
    temperature: float
    has_api_key: bool
    api_key_masked: str
    has_embedding_api_key: bool
    embedding_api_key_masked: str
    rerank_enabled: bool
    rerank_provider: str
    rerank_model: str
    rerank_api_base: str
    has_rerank_api_key: bool
    rerank_api_key_masked: str
    llm_configured: bool
    source: str  # db | env


class SettingsUpdate(BaseModel):
    """全部可选：只传想改的字段。api_key 传空字符串表示清除。"""

    api_base: str | None = None
    api_key: str | None = None
    chat_model: str | None = None
    embedding_provider: str | None = None
    embedding_model: str | None = None
    embedding_api_base: str | None = None
    embedding_api_key: str | None = None
    rerank_enabled: bool | None = None
    rerank_provider: str | None = None
    rerank_model: str | None = None
    rerank_api_base: str | None = None
    rerank_api_key: str | None = None
    temperature: float | None = None


class ProbeResult(BaseModel):
    ok: bool
    detail: str = ""


class SettingsTestRequest(BaseModel):
    """测试连接时可以带上弹窗里当前填写的值（不落库）。

    只在测试时生效，用于「改完地址先点测试、确认没问题再保存」的流程。
    字段为 None 表示沿用已保存的配置。
    """

    api_base: str | None = None
    api_key: str | None = None
    chat_model: str | None = None
    temperature: float | None = None
    embedding_provider: str | None = None
    embedding_model: str | None = None
    embedding_api_base: str | None = None
    embedding_api_key: str | None = None
    rerank_enabled: bool | None = None
    rerank_provider: str | None = None
    rerank_model: str | None = None
    rerank_api_base: str | None = None
    rerank_api_key: str | None = None


class SettingsTestOut(BaseModel):
    embedding: ProbeResult
    rerank: ProbeResult
    chat: ProbeResult
    # 本次测试实际使用的配置，方便核对「测的到底是不是我填的那个地址」
    api_base: str = ""
    embedding_api_base: str = ""
    rerank_api_base: str = ""


class ModelListRequest(BaseModel):
    """拉取模型列表时允许传未保存的地址/Key；None 表示沿用当前配置。"""

    api_base: str | None = None
    api_key: str | None = None


class ModelListOut(BaseModel):
    ok: bool
    models: list[str] = Field(default_factory=list)
    base: str = ""
    detail: str = ""


class ResetVectorsOut(BaseModel):
    reindexed_documents: int
    embedding_dim: int
