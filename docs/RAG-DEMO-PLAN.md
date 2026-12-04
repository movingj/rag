# RAG 演示项目落地方案（含 OCR / 异步导入 / 持久化 / 混合检索与重排）

> 范围：演示项目，不做多租户、评测平台、分片上传、复杂运维。
> 但保留用户明确要求的四项能力：扫描件 OCR、异步导入、向量持久化、混合检索与重排。

---

## 1. 最终架构

| 需求 | 选择 | 理由 |
| --- | --- | --- |
| Web + API 同项目 | Vercel Services（Beta） | 一个项目、一个域名，`/api/*` 走后端 |
| API 运行时 | **Container Runtime（Beta）+ Dockerfile** | OCR（opencv+onnxruntime ~220MB）和重排模型塞不进 500MB Python 函数包；容器镜像上限 2GB 压缩层，足够 |
| 异步导入 | **Vercel Queues push 消费者**（Python SDK `accept_and_handle`） | 不需要常驻 Daemon，避开 Hobby 的 5 Active CPU-hours / 420GB-hours 配额；处理完即释放 |
| 向量持久化 | **Neon Postgres + pgvector** | 一份库存元数据 + 向量 + 全文索引，无需额外向量服务 |
| 混合检索 | pgvector 余弦距离 + Postgres 全文检索 `tsvector`/`ts_rank`，RRF 融合 | 纯 SQL，无额外组件 |
| 重排 | 默认调用外部 Rerank API（Voyage / Cohere）；可选容器内 bge-reranker | 演示优先省事，避免镜像过大 |
| 文件存储 | 直接 POST 到 API（≤4.5MB） | 演示文档够用，不引入 Blob |
| 配置 | 环境变量 | Vercel 只读文件系统，不写 config.json |

```mermaid
flowchart LR
    UI[前端] -->|/api/*| API[FastAPI 容器服务]
    UI -->|直传小文件| API
    API --> PG[(Neon Postgres<br/>pgvector + 全文索引)]
    API -->|send| Q[Vercel Queues]
    Q -->|push callback| WH[/api/queue/ingest]
    WH --> PG
    API --> LLM[Embedding / Chat / Rerank API]
```

---

## 2. 四项能力怎么实现

### 2.1 扫描件 OCR

- `rapidocr-onnxruntime` 装在容器镜像里（不使用 Python 函数运行时，避免 500MB 包限制）。
- PDF 逐页用 pdfplumber 抽文本；**只有无文本层的页面**才渲染成图片走 RapidOCR。
- 首次调用加载模型约几秒，之后进程内复用单例。

### 2.2 异步导入

- API 收到文件 → 写入 `documents(status=pending)` → `send("ingest", {doc_id, file_bytes_or_key})` → 立即返回 `task_id`。
- Queue push 回调打到 `/api/queue/ingest`，用 `accept_and_handle(body, headers, lease_duration=300)` 处理。
- 消费者流程：解析 → OCR → 切分 → 批量向量化 → 写 pgvector → 更新任务状态。
- 失败由 Queues 自动重试（至少一次投递），任务表记录进度供前端轮询。
- 单个回调受函数时长限制（Hobby 300s / Pro 800s）；演示文档足够，超大文档后续拆成多条消息。

### 2.3 向量持久化

Neon Postgres 两张核心表：

```sql
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE documents (
  id TEXT PRIMARY KEY,
  filename TEXT NOT NULL,
  status TEXT NOT NULL,           -- pending / processing / ready / failed
  progress INT DEFAULT 0,
  created_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE chunks (
  id BIGSERIAL PRIMARY KEY,
  document_id TEXT REFERENCES documents(id) ON DELETE CASCADE,
  text TEXT NOT NULL,
  embedding vector(1024),         -- 维度和 embedding 模型一致
  tsv TSVECTOR GENERATED ALWAYS AS (to_tsvector('simple', text)) STORED
);

CREATE INDEX ON chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX ON chunks USING gin (tsv);
```

- 重导入同一文档：按 `document_id` 先删旧 chunk 再写新 chunk。
- 维度按实际 Embedding 模型调整：本地 BGE-small-zh-v1.5 为 `512`，Voyage voyage-4-lite 默认为 `1024`。
- 本地开发可运行 `./embedding/start.sh` 启动 OpenAI 兼容的 BGE 向量服务。

### 2.4 混合检索与重排

```sql
-- 两路召回（示意）
WITH vec AS (
  SELECT id, 1 - (embedding <=> :query_vec) AS vec_score
  FROM chunks ORDER BY embedding <=> :query_vec LIMIT 20
),
txt AS (
  SELECT id, ts_rank(tsv, plainto_tsquery('simple', :q)) AS txt_score
  FROM chunks WHERE tsv @@ plainto_tsquery('simple', :q) LIMIT 20
)
SELECT ... -- 归一化后 RRF 融合: score = Σ 1/(k + rank)
```

- RRF 融合两路候选（k 取 60）。
- 取前 N 条调用外部 Rerank API，按相关性重排，返回 top_k。
- Prompt 用重排后的片段生成答案，附上文件名与页码/块序号作为来源。

---

## 3. 目录结构

```
backend/
  Dockerfile               # 含 OCR 依赖的容器镜像
  main.py                  # FastAPI 路由（含 /api/queue/ingest 回调）
  db.py                    # SQLAlchemy + pgvector
  parsers.py               # PDF/DOCX/TXT + OCR
  chunking.py
  ark_client.py            # embed / chat / rerank
  rag.py                   # 混合检索 + RRF + 重排 + 问答
  queue_tasks.py           # 异步导入消费者
requirements.txt           # 容器内安装
vercel.json                # services + rewrites
frontend/                  # 可选，独立 service
```

---

## 4. vercel.json 骨架

```json
{
  "$schema": "https://openapi.vercel.sh/vercel.json",
  "services": {
    "frontend": { "root": "frontend/" },
    "backend": {
      "root": "backend/",
      "runtime": "container",
      "entrypoint": "Dockerfile"
    }
  },
  "rewrites": [
    { "source": "/api/(.*)", "destination": { "service": "backend" } },
    { "source": "/(.*)", "destination": { "service": "frontend" } }
  ]
}
```

> 容器服务需要监听 `PORT`（默认 80）。Queue 回调走同一个 FastAPI 路由 `/api/queue/ingest`，不需要额外的 `pyproject.toml` subscriber 配置。

---

## 5. 环境变量

| 变量 | 用途 |
| --- | --- |
| `DATABASE_URL` | Neon Postgres 连接串（含 pgvector） |
| `ARK_CHAT_BASE_URL` / `ARK_CHAT_API_KEY` / `ARK_CHAT_MODEL` | 对话模型 |
| `ARK_EMBEDDING_BASE_URL` / `ARK_EMBEDDING_API_KEY` / `ARK_EMBEDDING_MODEL` | Embedding（本地 BGE 填 `http://127.0.0.1:8081/v1`） |
| `EMBEDDING_DIM` | 向量维度，必须与模型一致 |
| `EMBEDDING_USE_INPUT_TYPE` | BGE / Voyage 设 `true`，OpenAI 风格服务设 `false` |
| `RERANK_BASE_URL` / `RERANK_API_KEY` / `RERANK_MODEL` | 外部重排 API（可选） |
| `VERCEL_QUEUE_TOKEN` 等 | Vercel Queues 注入的凭据 |

---

## 6. 明确不做

- 多租户 / RBAC / 配额
- 分片上传（文件 ≤4.5MB）
- 评测平台与金标集
- Daemon 常驻 Worker
- 独立向量数据库（用 Neon pgvector 代替）

---

## 7. 风险

| 风险 | 说明 |
| --- | --- |
| Services / Container Runtime / Queues 均为 Beta | 配置格式可能变动；业务代码与部署配置分离，便于调整 |
| 单回调 300s 上限 | 大文档需拆成多条队列消息；演示阶段限制文档大小 |
| 重排 API 有额外成本与延迟 | 可关掉重排降级为纯混合检索 |
| OCR 首次冷启动慢 | 容器常驻时仅首次加载；可接受 |
| Neon 免费层连接数 | 演示并发低，够用；注意函数内复用连接 |
