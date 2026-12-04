# RAG 知识库系统重构设计方案

> 目标：把当前单机 demo 重构成一个可生产部署、可观测、可评测、可演进的知识库系统。
> 本文给出模块划分、数据模型、接口契约、关键流程、技术选型与实施路线。

---

## 0. 背景与设计原则

### 0.1 现有系统的主要问题

| 问题 | 后果 |
| --- | --- |
| 向量库用 milvus-lite 落本地文件 | 与 Serverless / 多实例部署冲突，无法水平扩展 |
| 导入任务用进程内 `asyncio.Task` | 请求结束即冻结，任务状态不可靠，重启即丢 |
| 配置写在 `config.json` | 密钥入库、只读环境无法写入、多实例不一致 |
| 全量依赖打进函数包 | 810MB 超限；OCR 与核心能力强耦合 |
| 无检索质量评测 | 改 prompt / 换模型 / 调 chunk 全靠感觉 |

### 0.2 设计原则

1. **无状态 API + 独立 Worker**：所有耗时任务交给队列，API 只做校验与投递。
2. **一切状态外置**：文件进对象存储，元数据进关系库，向量进向量库，缓存进 Redis。
3. **端口与适配器**：核心逻辑不依赖具体厂商，Milvus / pgvector / Qdrant 可替换。
4. **全链路可观测**：每次检索与生成都留 trace，支持离线评测与在线反馈。
5. **渐进式复杂度**：第一阶段就能跑通，高级能力（混合检索、重排、查询改写）按需开启。

---

## 1. 总体架构

```mermaid
flowchart TB
    subgraph 接入层
        UI[Web UI<br/>React + Vite]
        API[REST API<br/>FastAPI]
    end

    subgraph 应用层
        KB[知识库/文档服务]
        ING[入库编排]
        RET[检索服务]
        GEN[生成服务]
        EVAL[评测服务]
    end

    subgraph 领域核心
        P[Parser<br/>解析/OCR]
        C[Chunker<br/>切分]
        E[Embedder<br/>向量化]
        V[VectorStore<br/>向量检索]
        R[Reranker<br/>重排]
        L[LLM<br/>生成]
    end

    subgraph 基础设施
        PG[(PostgreSQL<br/>元数据/任务)]
        VS[(Milvus/pgvector<br/>向量)]
        OSS[(S3/MinIO<br/>原文件)]
        RDS[(Redis<br/>缓存/队列)]
        MQ[Worker 集群]
    end

    UI --> API
    API --> KB & RET & GEN & EVAL
    KB --> ING
    ING --> MQ
    ING --> P --> C --> E --> V
    RET --> E --> V --> R
    GEN --> L
    KB --> PG & OSS
    RET --> RDS
```

### 1.1 部署视图

| 进程 | 职责 | 扩缩容依据 |
| --- | --- | --- |
| `api` | HTTP 入口，无状态 | CPU / QPS |
| `worker` | 解析、切分、向量化、索引 | 队列积压长度 |
| `scheduler` | 定时重索引、TTL 清理、评测任务 | 单例即可 |
| `postgres` | 元数据、任务、权限、配置 | 数据量 |
| `redis` | 缓存、限流、Celery broker | 命中率 / 内存 |
| `minio/s3` | 原始文件与解析产物 | 存储量 |
| `milvus` | 向量检索 | 向量数 / QPS |

本地一条 `docker compose up` 拉起全部；生产换成托管 PostgreSQL / Redis / S3 / Milvus，API 与 Worker 上 K8s。

---

## 2. 模块清单

| # | 模块 | 职责 | 关键实现 | 对外接口 |
| --- | --- | --- | --- | --- |
| 1 | 接入与鉴权 | 登录、租户隔离、RBAC、配额 | JWT + 租户 ID 强制注入 | `POST /auth/login` |
| 2 | 知识库管理 | 创建/复制/删除知识库，配置检索策略 | 每库独立 collection + 配置快照 | `/kb/*` |
| 3 | 文档管理 | 版本、状态机、元数据、启停、重试 | 状态机 + content_hash 幂等 | `/kb/{id}/documents/*` |
| 4 | 文件存储 | 直传、断点续传、生命周期 | S3 presigned URL | `POST /files/presign` |
| 5 | 解析与 OCR | PDF/DOCX/HTML/图片统一转文本 | pdfplumber + 可选 OCR 服务 | `Parser.parse()` |
| 6 | 切分与富化 | 结构切分、父子块、标题路径、token 计数 | 按标题/段落/表格切，重叠 10~15% | `Chunker.chunk()` |
| 7 | 向量化 | 批量、限速、重试、缓存、多模型版本 | 批大小 + token 估算 + 429 退避 | `Embedder.embed()` |
| 8 | 向量存储 | 写入、删除、过滤、混合检索 | Milvus/pgvector 适配器，payload 含 tenant_id | `VectorStore.search()` |
| 9 | 检索 | 查询改写、多路召回、RRF 融合、重排、MMR | dense + BM25 + rerank | `Retriever.retrieve()` |
| 10 | 生成 | Prompt 版本、引用、流式输出、拒答 | 模板渲染 + 来源标注 | `/chat/completions` |
| 11 | 任务编排 | 异步入库、进度、取消、失败重试 | Celery + 状态表 | `/tasks/*` |
| 12 | 缓存与限流 | 查询向量/检索结果/答案缓存，租户限流 | Redis + 语义缓存开关 | 中间件 |
| 13 | 可观测与评测 | Trace、指标、金标集、离线评测、反馈 | OpenTelemetry + Langfuse + 评测脚本 | `/eval/*`, `/feedback` |
| 14 | 管理配置 | 模型、prompt、检索参数热更新 | 配置表 + 版本号，DB 为准 | `/admin/*` |

---

## 3. 关键流程

### 3.1 文档入库

```mermaid
sequenceDiagram
    participant C as 客户端
    participant A as API
    participant S as 对象存储
    participant Q as 任务队列
    participant W as Worker
    participant D as PostgreSQL
    participant V as 向量库

    C->>A: 请求上传凭证
    A->>S: 生成 presigned URL
    C->>S: 直传文件（不经过 API）
    C->>A: 提交入库任务(file_key)
    A->>D: 建 document 记录(status=pending)
    A->>Q: 投递 ingest 任务
    A-->>C: 返回 task_id
    W->>S: 下载文件
    W->>W: 解析 → 切分 → 富化
    W->>W: 批量向量化(带缓存/限速)
    W->>V: 按 tenant+kb+doc 先删后写
    W->>D: 更新 chunk 元数据 / 状态=ready
    C->>A: 轮询 /tasks/{id} 拿进度
```

**幂等与一致性**

- `content_hash = sha256(file_bytes)`，同知识库内相同 hash 直接复用，不重复向量化。
- 每次入库生成 `version`，向量 payload 带上 `version`；删除旧版本用过滤删除，失败进重试队列。
- 任务状态机：`pending → parsing → chunking → embedding → indexing → ready`；任何步骤失败进入 `failed` 并记录可重试错误。
- Worker 崩溃后由 `scheduler` 扫描超时任务重新投递（至少一次语义，靠 content_hash + 先删后写保证最终一致）。

### 3.2 查询问答

```mermaid
sequenceDiagram
    participant C as 客户端
    participant A as API
    participant R as 检索服务
    participant V as 向量库
    participant X as 重排模型
    participant L as LLM

    C->>A: 提问(question, kb_id, top_k)
    A->>A: 鉴权 / 租户过滤 / 限流
    A->>R: retrieve(query, filters)
    R->>R: 查询改写(可选) + 查询向量缓存
    R->>V: 稠密召回 top_k*4 + BM25 召回 top_k*4
    V-->>R: 候选集
    R->>R: RRF 融合 → 去重 → MMR  diversity
    R->>X: cross-encoder 重排(可选)
    X-->>R: 排序后候选
    R-->>A: top_k 片段(带 doc_id / 页码 / 分数)
    A->>L: Prompt(系统约束 + 上下文 + 问题) 流式生成
    L-->>A: token 流 + 引用标记
    A-->>C: SSE 流(答案 + sources)
    A->>A: 记录 trace / 反馈入口
```

**关键策略**

- 检索过滤条件强制包含 `tenant_id` 与 `kb_id`，防止越权。
- 父子块：用小块检索、返回父块上下文，兼顾精度与完整度。
- 无命中时直接返回「知识库中没有相关内容」，不让模型自由发挥。
- Prompt 模板版本化，随 trace 一起落库，便于回放对比。

---

## 4. 数据模型

### 4.1 关系表（PostgreSQL）

```sql
-- 租户与用户
tenants(id, name, plan, quota_docs, created_at)
users(id, tenant_id, email, role, password_hash)

-- 知识库
knowledge_bases(
  id, tenant_id, name, description,
  embedding_model, vector_dim,
  retrieval_config JSONB,   -- top_k / hybrid / rerank / score_threshold
  status, created_at, updated_at
)

-- 文档与版本
documents(
  id, tenant_id, kb_id, filename, file_key, content_hash,
  size, status, enabled, latest_version,
  metadata JSONB, created_at, updated_at
)
document_versions(
  id, document_id, version, chunk_count, parser_version,
  chunk_config JSONB, created_at
)

-- 切分块元数据（向量本身在向量库）
chunks(
  id, tenant_id, kb_id, document_id, version,
  chunk_index, parent_id, heading_path,
  token_count, content_preview, vector_id, created_at
)

-- 任务
tasks(
  id, tenant_id, kb_id, document_id, type, status, stage,
  progress, error, payload JSONB, attempts,
  created_at, started_at, finished_at
)

-- 配置与评测
model_configs(id, tenant_id, kind, provider, model, params JSONB, enabled)
prompt_templates(id, tenant_id, name, version, content, is_active)
eval_datasets(id, tenant_id, name, created_at)
eval_cases(id, dataset_id, question, relevant_doc_ids, ground_truth)
eval_runs(id, dataset_id, config_snapshot JSONB, metrics JSONB, created_at)
feedback(id, tenant_id, query_id, rating, comment, created_at)
query_logs(
  id, tenant_id, kb_id, question, retrieved_chunk_ids,
  answer, latency_ms, model, prompt_version, created_at
)
```

### 4.2 向量 payload

```json
{
  "tenant_id": "t_123",
  "kb_id": "kb_456",
  "document_id": "doc_789",
  "version": 3,
  "chunk_id": "chunk_001",
  "parent_id": "parent_010",
  "heading_path": "产品手册 > 安装 > 网络配置",
  "text": "....",
  "token_count": 320,
  "source": { "file": "manual.pdf", "page": 12 }
}
```

> 集合按 `tenant_id + kb_id` 隔离或共用集合 + 分区键均可；小规模用共用集合 + 过滤，大规模按租户分集合。

---

## 5. 接口契约

### 5.1 领域端口（Python Protocol）

```python
from typing import Protocol, Any

class Parser(Protocol):
    def parse(self, data: bytes, filename: str) -> ParsedDocument: ...

class Chunker(Protocol):
    def chunk(self, doc: ParsedDocument, config: ChunkConfig) -> list[Chunk]: ...

class Embedder(Protocol):
    async def embed(self, texts: list[str]) -> list[list[float]]: ...
    @property
    def dim(self) -> int: ...

class VectorStore(Protocol):
    async def upsert(self, tenant_id: str, kb_id: str, vectors: list[VectorRecord]) -> None: ...
    async def search(self, tenant_id: str, kb_id: str, query_vec: list[float],
                     query_text: str, top_k: int, filters: dict | None = None) -> list[Hit]: ...
    async def delete_by_doc(self, tenant_id: str, kb_id: str,
                            document_id: str, version: int | None = None) -> None: ...

class Reranker(Protocol):
    async def rerank(self, query: str, hits: list[Hit], top_k: int) -> list[Hit]: ...

class LLM(Protocol):
    async def stream(self, messages: list[dict], **kwargs) -> AsyncIterator[str]: ...
```

### 5.2 REST 接口（节选）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/auth/login` | 登录，返回 JWT |
| POST | `/files/presign` | 获取直传凭证 |
| POST | `/knowledge-bases` | 创建知识库 |
| GET | `/knowledge-bases/{id}/documents` | 文档列表（状态/版本） |
| POST | `/knowledge-bases/{id}/documents` | 提交入库任务 |
| DELETE | `/documents/{id}` | 下线并删除向量 |
| GET | `/tasks/{id}` | 任务进度 |
| POST | `/retrieve` | 只检索，返回片段与分数 |
| POST | `/chat` | SSE 流式问答，带 sources |
| POST | `/feedback` | 点赞/点踩 |
| GET/POST | `/eval/datasets` `/eval/runs` | 评测集与评测任务 |
| GET/PUT | `/admin/config` | 模型/Prompt/检索参数 |

---

## 6. 技术选型

| 组件 | 选型 | 理由 | 备选 |
| --- | --- | --- | --- |
| API | FastAPI + Pydantic v2 | 异步、类型安全、OpenAPI 自动生成 | — |
| Worker | Celery + Redis | 成熟、重试/定时/监控完善 | ARQ / Dramatiq |
| ORM | SQLAlchemy 2 + Alembic | 迁移可控 | SQLModel |
| 元数据 | PostgreSQL 16 | JSONB、事务、全文检索兜底 | MySQL |
| 向量库 | Milvus（大规模）/ pgvector（小规模） | 统一 Protocol 后可切换 | Qdrant |
| 对象存储 | S3 / MinIO | presigned 直传，API 不碰大文件 | OSS / COS |
| 缓存 | Redis | 向量缓存、结果缓存、限流、broker | — |
| 稠密模型 | OpenAI 兼容接口（现有 Ark / Voyage） | 复用现有账号与计费 | 本地 bge-m3 |
| 稀疏检索 | BM25（Elasticsearch 或 pg 全文） | 混合召回提升命中 | SPLADE |
| 重排 | bge-reranker-v2 / Cohere Rerank | 精度提升最明显的一步 | LLM rerank |
| 观测 | OpenTelemetry + Langfuse + Prometheus | trace / eval / 指标一体 | 自建 |
| 前端 | React + Vite + Ant Design | 沿用现有技术栈 | — |

---

## 7. 质量保障与评测

### 7.1 离线评测集

每个知识库维护 20~50 条金标数据：

```json
{
  "question": "如何配置网络？",
  "relevant_chunk_ids": ["chunk_012", "chunk_013"],
  "ground_truth": "进入设置 > 网络，填写..."
}
```

### 7.2 指标

| 层 | 指标 | 用途 |
| --- | --- | --- |
| 检索 | Recall@K、MRR、NDCG@K | 调 chunk / 混合检索 / 重排 |
| 生成 | Faithfulness、Answer Relevancy、Context Precision | 调 prompt / 模型 |
| 系统 | P95 延迟、QPS、任务成功率、缓存命中率 | 容量规划 |
| 在线 | 点赞率、追问率、拒答率 | 发现真实问题 |

每次配置变更跑一遍 `eval run`，把指标快照存 `eval_runs`，防止「改完感觉更差了」却无法证明。

### 7.3 反馈闭环

点踩的 query 自动进入待复查队列；人工确认后补进金标集，形成回归用例。

---

## 8. 实施路线

| 阶段 | 交付 | 验收标准 |
| --- | --- | --- |
| P0 骨架 | 分层目录、配置、Docker Compose、认证、租户 | `docker compose up` 可跑通健康检查 |
| P1 入库 | 对象存储直传、解析、切分、向量化、Celery 任务、状态机 | 上传 PDF/DOCX 后状态到 `ready`，可检索 |
| P2 检索 | 向量适配层、混合召回、重排、引用 | Recall@5 达到基线（建议 ≥0.8） |
| P3 问答 | 流式生成、Prompt 版本、拒答、反馈 | 端到端问答带 sources，P95 < 5s |
| P4 前端 | 知识库管理、上传进度、问答、检索调试页 | 全流程在 UI 可操作 |
| P5 评测/观测 | Trace、指标、金标集、评测报告 | 每次变更有指标对比 |
| P6 加固 | 多租户配额、权限、限流、备份恢复、压测 | 通过并发与故障注入测试 |

---

## 9. 代码目录建议

```
backend/
  app/
    api/            # FastAPI 路由、依赖注入、SSE
    application/    # 用例编排：ingest / retrieve / chat / eval
    domain/         # 实体、Port 协议、纯业务规则（不依赖框架）
    infrastructure/ # Postgres/Redis/S3/Milvus/LLM 适配器
    worker/         # Celery tasks
    shared/         # 配置、日志、错误、trace
  tests/
    unit/ integration/ eval/
  migrations/       # Alembic
frontend/
  src/              # 页面、api client、状态管理
deploy/
  docker-compose.yml
  k8s/
docs/
```

**依赖方向**：`api → application → domain ← infrastructure`，domain 不反向依赖任何具体实现。

---

## 10. 从旧系统迁移

| 旧 | 新 |
| --- | --- |
| `backend/app/main.py` 单体路由 | 拆到 `api/` + `application/` |
| `VectorStore` / `MilvusStore` | `VectorStore` Protocol + 适配器 |
| `ark_client.py` | `LLM` / `Embedder` 适配器 + Redis 缓存 |
| `tasks.py` 内存任务 | Celery + `tasks` 表 |
| `config.json` | `model_configs` / `prompt_templates` 表 + 环境变量 |
| `uploads/` 落盘 | S3 presigned 直传 |
| `milvus_demo.db` | Milvus / pgvector 服务 |
| 无评测 | `eval_datasets` + `eval_runs` |

迁移策略：先并行运行两套，用同一批文档比对检索结果；指标持平后再切流。

---

## 11. 风险与权衡

| 风险 | 应对 |
| --- | --- |
| 混合检索 + 重排增加延迟 | 重排设为可开关；高并发时先关重排，按评测结果决定 |
| 向量库与关系库双写不一致 | 向量写入以 chunk 表为准，后台对账任务定期修复 |
| 多租户数据串库 | 所有查询强制注入 `tenant_id`，集成测试覆盖越权用例 |
| OCR 成本高 | 只对无文本层页面触发，异步执行，单独队列 |
| 模型/API 限流 | 全局令牌桶 + 指数退避 + 批大小自适应 |
| 成本失控 | 按租户统计 token 与存储，设置配额与告警 |

---

## 12. 最小可运行版本（建议第一步）

只做这几件事就能比现有 demo 稳定一个数量级：

1. PostgreSQL 存元数据 + 任务状态
2. S3/MinIO presigned 直传
3. Celery Worker 做解析/切分/向量化
4. pgvector 存向量（免去 Milvus 运维）
5. API 无状态，只做检索与问答
6. OpenTelemetry 记录每次问答的 retrieved chunk ids

跑通后再按 P2~P6 逐步加混合检索、重排、评测与前端。
