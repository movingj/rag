# MiniRAG

一个**尽量简洁**的 RAG（检索增强生成）系统，参考 [FastGPT](https://github.com/labring/FastGPT) 的核心设计。

**FastAPI + PostgreSQL/pgvector + Next.js**，单机可跑，无 Docker、无外部消息队列。**不填任何 API Key 也能完整跑通全链路。**

![控制台预览](docs/next-preview.png)

---

## 技术栈

| 层 | 选型 | 说明 |
|---|---|---|
| 前端 | Next.js 15 (App Router) + React 19 + TypeScript + Tailwind | 手写 SSE 解析，逐字流式渲染 |
| 后端 | FastAPI + SQLAlchemy 2.0 + Pydantic v2 | 全异步，OpenAPI 自动生成 |
| 存储 | PostgreSQL 16（Docker） | 业务数据与向量同库，可 JOIN |
| 向量 | pgvector 0.8（HNSW + 余弦） | `ORDER BY embedding <=> :q` |
| 全文 | 自实现 BM25（内存索引） | 中文用字符 bigram，不依赖分词器 |
| 重排 | 可选 cross-encoder / 本地 bigram | RRF 之后二次打分，失败自动降级 |

---

## 和 FastGPT 的对应关系

| FastGPT | MiniRAG | 说明 |
|---|---|---|
| Dataset（知识库） | `datasets` 表 | 检索隔离单位 |
| Collection（集合） | `documents` 表 | 一个上传的文件 |
| Data（数据块） | `chunks` 表 | 切分后的最小检索单元 |
| 训练队列 / 索引状态 | `documents.status` | pending → processing → ready / error |
| embedding 检索 | pgvector `<=>` | 数据库内完成，走 HNSW 索引 |
| fullTextRecall | `keyword_store.py` | BM25 |
| mixedRecall + RRF | `retriever.py` | 双路召回 + RRF 融合 |
| Rerank | `rerank.py` | 可选二次重排，兼容 `/rerank` 接口 |
| 知识库搜索节点 | `/api/search` | 只检索不生成，方便调参 |
| AI 对话节点 | `/api/chat` | SSE 流式，带引用 |

---

## 架构

```
┌──────────────────────────────────────────────┐
│  Next.js (web/)   React 19 + Tailwind        │
│  Sidebar / ChatPanel / MessageItem           │
└───────────────────┬──────────────────────────┘
                    │ fetch + SSE (CORS)
┌───────────────────▼──────────────────────────┐
│  FastAPI (app/)                              │
│  /api/datasets  /api/documents               │
│  /api/search    /api/chat                    │
└───────┬───────────────────────┬──────────────┘
        │ 入库                  │ 检索
┌───────▼────────┐    ┌─────────▼──────────────┐
│ ingest 流水线   │    │ 向量召回(pgvector)      │
│ parser         │    │ + BM25 召回             │
│ → splitter     │    │ → RRF → Rerank(可选)    │
│ → embedding    │    │ → Prompt → LLM 流式     │
└───────┬────────┘    └─────────┬──────────────┘
        └──────────┬────────────┘
        ┌──────────▼──────────────────────────┐
        │  PostgreSQL 16 + pgvector (Docker)  │
        │  datasets / documents / chunks      │
        │  chunks.embedding vector(512)       │
        │  HNSW 索引 · vector_cosine_ops      │
        └─────────────────────────────────────┘
```

**关键取舍**：向量不放在独立的向量数据库里，而是直接存进 `chunks.embedding` 这一列。好处是业务数据和向量同库同事务，删除文档时向量跟着级联删除，不会出现「库里删了、向量库里还留着」的脏数据。代价是千万级以上要单独分片——但那时候换 Qdrant 只需要改 `app/services/vector_store.py` 一个文件。

---

## 快速开始

### 1. 数据库

DSN 默认是 `postgresql://rag:ragpass@127.0.0.1:5432/minirag`，跑在 Docker 容器 `rag-postgres` 里（镜像 `pgvector/pgvector:pg16`，已内置 pgvector）。

首次需要建库并启用扩展（容器里 `rag` 是超级用户，可以直接建）：

```bash
docker exec rag-postgres psql -U rag -d postgres -c "CREATE DATABASE minirag OWNER rag;"
docker exec rag-postgres psql -U rag -d minirag -c "CREATE EXTENSION vector;"
```

**用自己的 PostgreSQL** 也可以，只要改 `.env` 里的 `DATABASE_URL`，并保证：

```sql
CREATE ROLE rag LOGIN PASSWORD 'ragpass';
CREATE DATABASE minirag OWNER rag;
\c minirag
CREATE EXTENSION vector;   -- 需要超级用户执行一次
```

> 表结构由应用启动时自动创建（`Base.metadata.create_all`）。注意它**只建不存在的表**，不会改动同名旧表——如果目标库里已有异构的 `documents`/`chunks`，请换一个库名。

### 2. 后端

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env        # 可选：填 API_KEY 接真模型
uvicorn app.main:app --reload --port 8000
```

接口文档 <http://127.0.0.1:8000/docs>。

### 3. 前端

```bash
cd web
npm install
cp .env.local.example .env.local   # 后端地址，默认 127.0.0.1:8000
npm run dev
```

打开 <http://127.0.0.1:3000>。

> 前端只有一个，就是 Next.js 这个。后端 8000 端口**不提供页面**，访问根路径会 307 跳到前端（跳转地址由 `.env` 的 `FRONTEND_URL` 控制）。

### 界面

最左侧图标栏切换「对话 / 知识库 / 接入」，知识库页参考 FastGPT 的三栏布局：

- **数据集**：文件表格、状态、片段数、分块预览、重新索引、拖拽导入
- **搜索测试**：左右分栏，可调搜索方式 / 引用上限 / 最低相关度，带测试历史
- **配置**：知识库 ID、索引模型、名称与介绍编辑，可在此删除知识库

对话页顶栏的「历史对话」会列出已保存的会话（按知识库过滤），点一条即可恢复上下文；「+ 新对话」开新会话但不删除旧记录。当前会话 ID 存在浏览器本地，刷新或切换知识库后会自动恢复到该库最近一次的会话。

「接入」页把 Agent 接入配置做成了**一键复制**：MCP 配置里的 Python 与 `mcp_server.py` 路径由后端自动填好，Function Calling 的 curl 示例也会自动带上当前 API 地址，不用再手动替换占位符。

深链：<http://127.0.0.1:3000/?view=kb> 直达知识库页，`?view=agent` 直达接入页，`?settings=1` 直达模型配置。

### 灌演示数据

```bash
.venv/bin/python scripts/seed_demo.py
```

### 配置大模型 Key

打开界面右上角「模型配置」，或直接调接口：

```bash
curl -X PUT http://127.0.0.1:8000/api/settings \
  -H 'Content-Type: application/json' \
  -d '{"api_base":"https://api.deepseek.com/v1","api_key":"sk-xxx","chat_model":"deepseek-chat"}'

curl -X POST http://127.0.0.1:8000/api/settings/test   # 实测 embedding + 重排 + 对话
```

配置存在数据库 `app_settings` 表里，**保存即生效，不用重启**，优先级高于 `.env`。`GET /api/settings` 只返回掩码（`sk-1…cdef`），不返回明文。

**「测试连接」测的是面板里当前填写的值，不是已保存的值。** 改完地址可以先点测试确认通了再保存；测试过程不写库、也不影响正在服务的进程（后端用局部变量覆盖，不碰全局 `settings`）。也可以直接把想试的配置放进请求体：

```bash
curl -X POST http://127.0.0.1:8000/api/settings/test \
  -H 'Content-Type: application/json' \
  -d '{"api_base":"https://new-api.example.com/v1","api_key":"sk-new","chat_model":"gpt-4o-mini"}'
# body 留空 {} 时按已保存的配置测试
# 响应里额外带 api_base / embedding_api_base / rerank_api_base，即本次实际请求的地址
```

面板里内置了 OpenAI / DeepSeek / 通义千问 / 本地 Ollama 四个预设，点一下就把地址和模型名填好。

对话模型支持从服务拉取列表：打开配置面板会自动拉取一次，也可以点「获取列表」刷新。输入框带候选列表，既能选也能直接手输。后端走 OpenAI 兼容的 `GET {api_base}/models`，过滤掉 embedding / rerank / TTS / 图像等明显非对话模型；拉取失败只提示，不影响手动输入。未保存的 Key 也能用于拉取：

```bash
curl -X POST http://127.0.0.1:8000/api/settings/models \
  -H 'Content-Type: application/json' \
  -d '{"api_base":"https://api.deepseek.com/v1","api_key":"sk-xxx"}'
# body 留空 {} 时沿用当前已保存的配置
```

### 向量模型独立配置

对话和向量可以走**两个不同的服务**。面板「向量检索」区里的「向量服务地址」「向量服务 Key」留空时，自动复用上面的对话配置；填了就各自独立生效。

典型场景：DeepSeek 只提供对话、不提供 embedding，向量部分交给别家。

```bash
curl -X PUT http://127.0.0.1:8000/api/settings \
  -H 'Content-Type: application/json' \
  -d '{
    "api_base": "https://api.deepseek.com/v1",
    "api_key": "sk-deepseek",
    "chat_model": "deepseek-chat",
    "embedding_provider": "openai",
    "embedding_api_base": "https://api.siliconflow.cn/v1",
    "embedding_api_key": "sk-siliconflow",
    "embedding_model": "BAAI/bge-m3"
  }'
```

`POST /api/settings/test` 返回的 embedding 详情里会带上实际解析到的地址（`bge-m3 · 1024 维 · https://api.siliconflow.cn/v1`），一眼能看出到底连的哪个服务。解析规则在 `app/services/embedding.py::resolve_embedding_endpoint()`，专用配置优先、留空回退。

### Rerank 二次重排

RRF 只融合排名，不理解 query 和候选片段的语义关系。开启 Rerank 后，会在「向量 + BM25 召回 → RRF 融合」之后，把 query 和每个候选一起打分再排一次序；命中结果的 `source` 会从 `hybrid` 变成 `rerank`。它不改向量维度，也不需要重建索引。

在「模型配置 → 结果重排」里打开开关，有两种方式：

| 方式 | 说明 |
|---|---|
| `local` | 本地字符 bigram 重叠度，零 Key、零成本，用来验证链路；同分时回退到原 RRF 分数排序 |
| `openai` | 调用 OpenAI 兼容的 `/rerank` 端点，兼容硅基流动 / Jina / Cohere 风格响应 |

推荐走界面；也可以直接调接口：

```bash
# 零配置验证
curl -X PUT http://127.0.0.1:8000/api/settings \
  -H 'Content-Type: application/json' \
  -d '{"rerank_enabled":true,"rerank_provider":"local"}'

# 接外部重排模型
curl -X PUT http://127.0.0.1:8000/api/settings \
  -H 'Content-Type: application/json' \
  -d '{
    "rerank_enabled": true,
    "rerank_provider": "openai",
    "rerank_model": "BAAI/bge-reranker-v2-m3",
    "rerank_api_base": "https://api.siliconflow.cn/v1",
    "rerank_api_key": "sk-xxx"
  }'

curl -X POST http://127.0.0.1:8000/api/search \
  -H 'Content-Type: application/json' \
  -d '{"query":"RRF 是什么","dataset_ids":["<dataset_id>"],"top_k":5}'
```

地址和 Key 都可以留空：按「重排专用 → 向量服务 → 对话服务」依次回退，所以硅基流动同时提供 embedding 和 rerank 时，只填一次向量服务地址即可。`POST /api/settings/test` 会返回 `rerank` 探测结果，例如 `本地 bigram · 得分 0.2500` 或 `BAAI/bge-reranker-v2-m3 · 得分 0.9312 · https://api.siliconflow.cn/v1`。

重排是增强项，**不是主链路依赖**：接口超时、Key 无效、响应格式不对都只会记一条 warning，检索沿用原 RRF 排序继续返回，不会让问答失败。开启重排时会跳过原来的 `score_threshold` 过滤，因为重排分数与 RRF 分数不在同一量纲；当前版本不在重排后再做阈值过滤。

### 接入 Agent

MiniRAG 可以把知识库能力暴露给外部 Agent，有三种接入方式，**共用同一份工具实现**（`app/services/agent_tools.py`）。

界面左侧「接入」页已经把下面这些配置做成了一键复制：MCP JSON 里的路径由后端 `GET /api/tools/setup` 自动填好，Function Calling 的示例也会自动带上当前 API 地址。直接打开 `?view=agent` 就能看到。

#### 方式一：MCP Server（推荐）

标准 MCP stdio 服务，Cursor / Claude Desktop / Cline 等都能直接连：

```json
{
  "mcpServers": {
    "minirag": {
      "command": "/绝对路径/python_rag/.venv/bin/python",
      "args": ["/绝对路径/python_rag/scripts/mcp_server.py"]
    }
  }
}
```

配置里不需要额外填数据库地址——MCP server 复用 `.env` 的 `DATABASE_URL`，也会读取数据库里保存的模型配置。

#### 方式二：OpenAI Function Calling

不装 MCP 也能用。`GET /api/tools` 返回的数组可直接塞进 `chat.completions` 的 `tools` 参数，模型产出 `tool_calls` 后逐个打到 `POST /api/tools/call`：

```bash
curl http://127.0.0.1:8000/api/tools

curl -X POST http://127.0.0.1:8000/api/tools/call \
  -H 'Content-Type: application/json' \
  -d '{"name":"search_knowledge","arguments":{"query":"RRF 是什么","top_k":3}}'
```

#### 方式三：提示词接入

如果外部 Agent 已经能发 HTTP 请求、但没有 Function Calling / MCP，可以直接把一段系统提示词塞给它。界面「接入」页的「方式三」会生成带**当前服务地址、工具清单、调用约定和示例**的完整提示词，同样一键复制。

```text
把 GET /api/tools/setup 返回的 prompt 字段作为 System Prompt 使用
```

需要说清楚：**提示词本身不能凭空产生网络能力**。Agent 至少要有一个浏览器或 HTTP 请求工具；如果完全没有工具调用能力，只能用 MCP 或 Function Calling。

#### 可用工具

| 工具 | 作用 |
|---|---|
| `list_datasets` | 列出全部知识库及文档/片段数 |
| `search_knowledge` | 混合检索，返回带分数的原文片段 |
| `ask_knowledge` | 检索 + 生成回答，带引用来源 |
| `list_documents` | 列出指定知识库的文档及状态 |
| `get_document_chunks` | 读取文档的原始分块 |
| `create_dataset` | 新建知识库 |
| `add_text_document` | 写入一段文本并立即切分索引 |
| `delete_document` | 删除文档及全部片段 |

所有工具都返回 `{"ok": true, "data": ...}`，失败返回 `{"ok": false, "error": "..."}`，不抛 HTTP 500——Agent 拿到错误后可以自己改参数重试。`dataset_ids` 留空表示检索全部知识库，也支持传 `dataset_names` 按名称模糊匹配。

验证：

```bash
.venv/bin/python scripts/test_mcp.py   # 真实 MCP 客户端走 stdio
```

### 自检

```bash
.venv/bin/python scripts/smoke_test.py
```

不启动 HTTP 服务，用 ASGI 直接跑完整链路：建库 → 上传 → 索引 → 三种检索模式对比 → 本地 Rerank（开启后还原） → 非流式问答 → 流式 SSE → **删除文档（含级联校验与重复删除 404）** → 清理。

---

## 部署到 Vercel

现在用**一个 Vercel 项目 + Services** 同时托管前后端：Next.js 前端和 FastAPI 后端一起构建、共享同一个域名。仓库里已经写好了对应配置，环境变量模板见 `vercel.env.example`。

> Services 目前是 Vercel 的 Beta 能力，所有套餐可用；如果更看重稳定性，也可以改回两个项目分别部署。

### 1. 使用自定义公网 PostgreSQL

Vercel **访问不到本机的 Docker PostgreSQL**。你自己的公网 PostgreSQL 可以直接用，不需要改用 Vercel Postgres——只需在**同一个 Vercel 项目**的环境变量里设置 `DATABASE_URL`：

```text
DATABASE_URL=postgresql://user:pass@host:5432/dbname?sslmode=require
```

前置条件：

- 数据库允许 Vercel 出口 IP 连接（或开放公网并限制账号权限）；
- 已安装 `pgvector`。应用会尝试 `CREATE EXTENSION IF NOT EXISTS vector`，但如果没有权限，请让 DBA 先执行一次：

```sql
CREATE EXTENSION IF NOT EXISTS vector;
```

- 建议强制 SSL；如果走 PgBouncer 等连接池的事务模式并遇到 prepared statement 报错，优先切换到会话模式；
- 不要把带密码的 DSN 提交进 Git，只在 Vercel 项目环境变量里填。

部署前可以在本地用同一条 DSN 自检：

```bash
DATABASE_URL='postgresql://user:pass@host:5432/dbname?sslmode=require' \
  .venv/bin/python scripts/check_db.py
```

脚本会脱敏打印 DSN，检查连通性、pgvector 版本，以及 `chunks.embedding` 的维度是否与 `EMBEDDING_DIM` 一致。若有建扩展权限，也可以加 `--create-extension`。

#### 表结构自动同步（不需要手动建表）

**部署到一个新的 PostgreSQL 时什么都不用做**：第一次收到请求时，应用会自动按 `app/models.py` 的定义建表、建索引。旧的库也照样能用——已有表不会被重建，只会补上缺的列和索引。

具体行为：

| 场景 | 自动处理 |
| --- | --- |
| 全新空库 | 建全部表 + 索引 |
| 旧库缺表 | 建缺的表 |
| 旧库缺列（如 `documents.dataset_id`） | `ALTER TABLE ADD COLUMN` 补上 |
| 旧库缺索引 | 按 ORM 声明补建 |
| 表里已有数据、新列又是 `NOT NULL` 且无默认值 | 跳过该列并打 WARNING（避免启动崩溃） |

实现上有三点值得知道：

- **不靠手写清单**。期望的表和列直接从 SQLAlchemy 的 `Base.metadata` 读出来跟实际库对比，所以以后在 `models.py` 里加了字段，**下次部署就自动生效，不用记得去某处登记**。（早期版本就是一份手写清单，漏了 `documents.dataset_id`，导致升级后所有文档接口报 `column documents.dataset_id does not exist`。）
- **成功一次就缓存**。同一个进程内只做一次结构检查，之后每个请求只多一次布尔判断，没有额外开销。
- **失败带冷却自动重试**。数据库暂时不可达时不会每个请求都去重试（15 秒冷却），但库恢复后**无需重启**，下一个请求会自动重试并完成建表。

只补「缺的列和索引」，不改类型、不删列、不动已有约束——那属于数据库迁移工具的职责。

### 2. 部署单项目 Services

- 从 Git 仓库新建 Vercel Project，**Root Directory 保持仓库根目录**。
- Application / Framework Preset 让 Vercel 自动识别即可；根 `vercel.json` 会声明两个 service：
  - `web`：目录 `web/`，框架 Next.js；
  - `api`：目录 `.`，入口 `app.main:app`。
- 路由规则写在根 `vercel.json`：
  - `/api/*`、`/docs`、`/openapi.json` → `api` service；
  - 其他路径 → `web` service。

> ⚠️ **`destination.service` 的值必须是 `services` 里定义过的名字**（这里是 `api` 和 `web`）。
> 写成 `app`、`backend` 之类的名字时，Vercel **构建阶段不会报错**，但请求会返回 **404**——
> 因为路由指向了一个不存在的 service。改动 `vercel.json` 后跑一次校验：
>
> ```bash
> .venv/bin/python scripts/check_vercel.py
> ```
>
> 脚本会检查每个 rewrite 的 service 名是否存在、root 目录是否真实、`entrypoint` 能否导入、
> **以及依赖是否真的声明在 `pyproject.toml` 里**。
>
> 另外，service 收到的是**原始请求路径**：`/api/health` 到达后端仍是 `/api/health`，
> 所以后端路由本来就带 `/api` 前缀，两边天然对齐，不需要在 rewrite 里做路径重写。

> ⚠️ **`pyproject.toml` 一旦存在，Vercel 就只从它解析依赖，完全忽略 `requirements.txt`。**
>
> 这条踩过坑：之前 `pyproject.toml` 里只有 `[tool.vercel]`（为了指定 entrypoint），没有
> `[project] dependencies`，于是 Vercel 认为项目零依赖，什么都没装，线上直接报：
>
> ```text
> File "/var/task/app/main.py", line 12, in <module>
>     from fastapi import FastAPI
> ModuleNotFoundError: No module named 'fastapi'
> ```
>
> 现在依赖同时写在 `pyproject.toml` 的 `[project] dependencies` 和 `requirements.txt` 里，
> `scripts/check_vercel.py` 会校验两份是否一致。**改依赖时两个文件都要改。**

- 所有环境变量都填在这一个项目里。**前端不需要配 `NEXT_PUBLIC_API_BASE`**，留空或不加都行：

```text
NEXT_PUBLIC_API_BASE=
```

留空表示走同源请求，浏览器会访问 `https://<project>.vercel.app/api/...`，不需要额外 CORS 或 API 域名。`NEXT_PUBLIC_*` 是构建时注入的，改完要重新部署。

> ⚠️ **千万不要在这里填 `http://127.0.0.1:8000`。** 那是本地开发用的地址，浏览器会去请求**用户自己的电脑**，所有接口都会失败。同理，如果部署后接口请求的是 `127.0.0.1:8000`，说明这个变量被配成了本地地址——删掉它然后 Redeploy。
>
> 补充一个坑：Next.js 在构建时会把「值为空字符串的 `NEXT_PUBLIC_*`」优化掉，变量在 bundle 里变成 `undefined`。所以代码里不能写 `env ?? "http://127.0.0.1:8000"`，否则空值会回退成本地地址。`web/lib/api.ts` 已改为「显式配了非空地址才用，否则一律走同源相对路径」。

- Vercel 会自动注入 `VERCEL=1`。代码据此做了三件事：
  - 上传目录从项目内 `data/` 切到 `/tmp/minirag`（只有 `/tmp` 可写）；
  - 数据库连接改用 `NullPool`，避免 Serverless 留下闲置连接；
  - 文档上传和「重建向量索引」改为**同步完成**，不依赖响应后的 `BackgroundTasks`。

部署完成后按顺序验证这三个接口：

```bash
# 1) 依赖装好了吗？不碰数据库，最快确认后端能否加载
curl https://<project>.vercel.app/api/health/boot

# 2) 服务正常吗？db_error 非 null 就是数据库初始化失败，原因直接写在里面
curl https://<project>.vercel.app/api/health

# 3) 连的是哪个库？结构齐不齐？
curl https://<project>.vercel.app/api/health/db

# 4) 缺表就直接建（幂等）
curl "https://<project>.vercel.app/api/health/db?init=true"
```

`/api/health/boot` 的 `modules` 里如果出现 `MISSING`，就是依赖没装上（见上面 `pyproject.toml` 那条）。

打开 `https://<project>.vercel.app/?view=agent` 可直接看到接入指引。

### 3. 配了 DATABASE_URL 却没生效？按这个顺序排查

后端**只从进程环境变量读配置**，优先级是「环境变量 > `.env` > 代码默认值」。下面的清单按命中率从高到低排：

1. **改完环境变量必须重新部署**。Vercel 不会给已存在的部署热更新环境变量——这是最常见的「配了但没读到」。在 Deployments 里对最新一次部署点 Redeploy。**注意：`settings` 是进程启动时读一次的模块级单例，不重新部署就永远是旧值。**
2. **作用域要勾对**。在 Project Settings → Environment Variables 里，Production / Preview / Development 三个环境是分开的；只在 Development 里加了，生产环境仍然读不到。检查时看清列表里那个变量后面标的环境标签。
3. **确认加在了这个项目上**。如果是两项目部署，变量要加在**后端项目**里；单项目 Services 下两个 service 共享同一组变量，不需要单独给 `api` 配。
4. **变量名拼写**。代码认 `DATABASE_URL`，另外自动兜底 `POSTGRES_URL` / `DATABASE_URL_UNPOOLED` / `POSTGRES_PRISMA_URL` / `POSTGRES_URL_NON_POOLING`（Neon / Supabase 集成注入的常见名字）。但 `DATABASE_URI`、`DB_URL`、`DATABASE_URL_PROD` 这类名字**不认**——诊断接口会把它们列在 `env.other_db_like_vars` 里。
5. **值里不要带引号**。从文档复制时容易带上 `"`，代码会剥掉成对引号，但更稳妥的写法是不加引号。

改完重新部署，先看这两个地方确认：

```bash
# 1) 看实际连的库、配置来源、环境里有哪些数据库变量（全部脱敏）
curl https://<project>.vercel.app/api/health/db

# 2) 看函数启动日志，第一行就会打印脱敏 DSN 和来源
#    Vercel → 项目 → Logs，筛选 /api/* 的请求
```

`/api/health/db` 的返回里：

- `dsn`：脱敏后的连接串，确认 host / 库名是不是你期望的那个；
- `source`：`env:DATABASE_URL` 表示从该环境变量读到，`env:POSTGRES_URL` 表示走的是别名兜底，`.env` 表示读的是仓库里的 `.env`，`default` 表示**两边都没有、正在用代码里的本地默认值**；
- `env.found`：**当前进程里真实存在的数据库变量**，值已脱敏。这里是空的 → 变量根本没注入到这个 service；
- `env.other_db_like_vars`：名字像数据库连接但不被识别的变量，通常是拼错了；
- `connected` / `database` / `user`：真实连接结果，能直接看出是不是连到了别的库。

启动日志形如：

```text
 数据库    : postgresql://user:***@host:5432/dbname（来自 env:DATABASE_URL）
```

在 Vercel 上看到 `（来自 default）` 时，日志还会额外打一条 `ERROR`，把「找到的数据库变量」和「疑似拼错的变量」一并列出。

#### 如果 `source` 是 `default`、`env.found` 是空的

说明变量确实没到进程里，与代码无关。按这个顺序确认：

1. Vercel → Settings → Environment Variables，`DATABASE_URL` 那一行的环境标签是否包含 **Production**；
2. 变量是否加在**这个项目**（不是同账号的另一个项目）；
3. 加完是否点了 **Redeploy**（改代码和改变量是两件事，只 push 代码不会带上新变量）；
4. 打开 `https://<project>.vercel.app/api/health/db` 时，域名是不是你以为的那个部署——预览域名和正式域名的变量可能不同。

#### 如果 `env.found` 里有、但 `connected` 是 `false`

说明变量读到了，问题在数据库侧：IP 白名单（Neon / Supabase 默认放行所有 IP，自建库常需要加 `0.0.0.0/0` 或 Vercel 出口 IP）、SSL 要求（加 `?sslmode=require`）、账号权限、库名不存在。

### 4. 接口返回 500 怎么办

部署后 `/api/datasets` 这类接口报 500，最常见的原因**不是代码问题，而是数据库结构没同步**（表没建、或列没补）。

**大多数情况下什么都不用做**——库恢复或结构补齐后，下一个请求会自动重试完成同步（详见上面的「表结构自动同步」）。下面的内容是出问题时用来定位的。

从 0.1.0 起，未捕获异常不再只返回一句 `Internal Server Error`，而是带上真实原因和修复建议：

```json
{
  "detail": "ProgrammingError: (psycopg.errors.UndefinedColumn) column documents.dataset_id does not exist ...",
  "hint": "数据表还没建出来。访问 /api/health/db?init=true 自动建表；若提示无权创建 vector 扩展，需用超级用户执行 CREATE EXTENSION vector;"
}
```

`detail` 是异常类型 + 前 300 个字符（不含堆栈，避免泄露文件路径）；`hint` 会按错误特征给出对应的下一步操作。

**想立刻强制同步一次**（跳过缓存和冷却）：

```bash
curl "https://<project>.vercel.app/api/health/db?init=true"
```

它会立即重试建表 / 补列 / 补索引（幂等，重复调用无害），并把结果写回 `init` 字段：

- `"init": "ok"` —— 同步成功，再访问一次业务接口即可；
- `"init": "failed: RuntimeError: 数据库缺少 pgvector 扩展，且当前账号无权创建。..."` —— 当前账号不是超级用户，需要 DBA 先执行一次：

  ```sql
  CREATE EXTENSION vector;
  ```

  之后不用重启也不用重新部署，冷却期一过（15 秒）下一个请求会自动完成建表；也可以再访问一次 `?init=true` 立即触发。

`/api/health/db` 还会返回结构检查结果，不用再猜：

| 字段 | 含义 |
| --- | --- |
| `schema.ready` | 本进程内结构是否已成功同步过 |
| `schema.error` | 上一次同步失败的原因 |
| `pgvector` | 已装扩展的版本号，`null` 表示没装 |
| `tables` | `public` schema 下现有的表 |
| `missing_tables` | 按 ORM 模型推导出的缺失表（不是硬编码清单，新增模型会自动纳入） |
| `missing_columns` | 每张表缺哪些列，例如 `{"documents": ["dataset_id"]}` |
| `chunks_embedding` | `chunks.embedding` 的实际类型，例如 `vector(512)`；与 `EMBEDDING_DIM` 不一致时检索会报维度错误 |
| `hint` | 结构不完整时的修复提示 |

其他常见 500 的 `hint` 对照：

| 异常特征 | 真实原因 | 处理 |
| --- | --- | --- |
| `relation "x" does not exist` | 表没建 | 一般会自动建；想立刻生效用 `?init=true` |
| `column x.y does not exist` | 旧库缺列 | 同上，会自动 `ALTER TABLE` 补列 |
| `type "vector" does not exist` | 缺 pgvector 扩展 | 超级用户执行 `CREATE EXTENSION vector;` |
| `password authentication failed` / `connection refused` | 连接串或网络问题 | 检查 `DATABASE_URL`、IP 白名单、`sslmode=require` |
| `expected ... dimensions` | 向量维度不匹配 | 让 `EMBEDDING_DIM` 与库里的列定义一致 |

另外 `/api/health` 的 `db_error` 字段会保留**启动时**的初始化错误。它是 `null` 说明启动阶段数据库是通的；非 `null` 说明那一次初始化就失败了，具体原因直接写在里面，不必翻 Vercel 日志。

### 5. 已知限制

- Services 仍是 Beta；升级或配置变更以 Vercel 当前文档为准。
- `/tmp` 里的原始上传文件**不保证跨请求保留**。片段已经写进数据库，检索正常；但「重新索引」可能因为找不到原文件而失败，需要重新上传，或后续接 Vercel Blob 存原文件。
- Serverless 函数有执行时长上限。切分 + embedding + 入库是同步完成的，超大文档或慢 embedding 可能超时，建议先传小文档验证。
- MCP stdio Server 不适合 Serverless，仍需在本地或常驻机器运行；页面里 MCP 配置显示的是当前机器的绝对路径。
- Function Calling 和提示词接入可以直接使用公网 API 地址，不受上面的限制。

---

## 目录结构

```
app/                        # FastAPI 后端
├── main.py                 # 入口、生命周期、CORS
├── config.py               # 全部可调参数
├── database.py             # 连接池 + pgvector 扩展检查 + 维度校验
├── models.py               # ORM（含 Vector 列与 HNSW 索引）
├── schemas.py
├── api/                    # datasets / documents / search / chat / settings / tools
└── services/
    ├── parser.py           # pdf/docx/md/txt/html/csv → 纯文本
    ├── splitter.py         # 段落优先 + 句子边界 + 自适应重叠
    ├── tokenizer.py        # 英文按词、中文按 bigram
    ├── embedding.py        # OpenAI 兼容 + mock 双 provider
    ├── vector_store.py     # pgvector 余弦检索（很薄）
    ├── keyword_store.py    # 内存 BM25
    ├── retriever.py        # 双路召回 + RRF + 可选重排
    ├── rerank.py           # OpenAI 兼容 / 本地 bigram 二次重排
    ├── llm.py              # 流式 chat completions
    ├── rag.py              # 检索 → Prompt → 生成
    ├── runtime_config.py   # 数据库配置覆盖 .env
    ├── ingest.py           # 入库流水线
    └── agent_tools.py      # 8 个 Agent 工具，MCP 与 HTTP 共用

vercel.json                 # Vercel Services：web + api 两个 service 与路由
pyproject.toml              # Vercel 入口 app.main:app
.python-version             # Python 3.13
vercel.env.example          # 两个 Vercel 项目的环境变量模板

web/                        # Next.js 前端（Vercel Services 中的 web service）
├── app/page.tsx            # 状态编排 + 对话/知识库/接入三视图
├── components/
│   ├── AgentPage.tsx       # Agent 接入指引与一键复制
│   ├── IconRail.tsx        # 最左侧图标导航
│   ├── KnowledgeBasePage.tsx # FastGPT 风格知识库页（数据集/搜索测试/配置）
│   ├── Dialog.tsx          # 应用内 prompt/confirm 弹窗
│   ├── Sidebar.tsx         # 对话页侧栏
│   ├── ChatPanel.tsx       # 消息区 + 输入框
│   ├── MessageItem.tsx     # 气泡 + 引用
│   └── SettingsDialog.tsx  # 模型配置面板
└── lib/
    ├── api.ts              # 类型化客户端 + SSE 异步生成器
    └── types.ts

scripts/
├── pg.sh                   # Docker 数据库启停
├── check_db.py             # 检查公网 PostgreSQL / pgvector / 向量维度
├── seed_demo.py            # 灌演示数据
├── smoke_test.py           # 端到端自检
├── mcp_server.py           # MCP stdio server
├── test_mcp.py             # 真实 MCP 客户端自检
└── demo_docs.py            # 演示文档
```

---

## API

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/datasets` | 创建知识库 |
| GET | `/api/datasets` | 列出知识库（含文档数、片段数） |
| PATCH | `/api/datasets/{id}` | 修改知识库名称 / 介绍 |
| DELETE | `/api/datasets/{id}` | 删除知识库（级联删文档和向量） |
| POST | `/api/datasets/{id}/documents` | 上传文档（multipart，多文件） |
| GET | `/api/datasets/{id}/documents` | 文档列表与索引状态 |
| GET | `/api/documents/{id}/chunks` | 查看切分结果 |
| POST | `/api/documents/{id}/reindex` | 重新索引 |
| POST | `/api/search` | 纯检索，可切 vector / keyword / hybrid |
| POST | `/api/chat` | RAG 问答，`stream: true` 返回 SSE |
| GET | `/api/chat/conversations` | 历史会话列表，可按 `dataset_id` 过滤 |
| GET | `/api/chat/conversations/{id}/messages` | 读取某个会话的消息 |
| DELETE | `/api/chat/conversations/{id}` | 删除某个会话 |
| GET | `/api/settings` | 当前模型配置（Key 只返回掩码） |
| PUT | `/api/settings` | 修改配置，立即生效 |
| POST | `/api/settings/test` | 实测 embedding / rerank / 对话连通性 |
| POST | `/api/settings/models` | 拉取对话模型列表（可传未保存的地址 / Key） |
| POST | `/api/settings/reset-vectors` | 按新维度重建向量表并重新索引 |
| GET | `/api/tools` | OpenAI Function Calling tools 数组 |
| GET | `/api/tools/setup` | 生成可直接复制的 MCP 配置与 Function Calling 示例 |
| POST | `/api/tools/call` | 执行一个 Agent 工具调用 |
| GET | `/api/health` | embedding / LLM / 检索模式 / 重排状态 |

### 流式协议

```
event: meta       {"conversation_id": "..."}
event: citations  {"citations": [{index, document_name, score, snippet}]}
event: delta      {"text": "增量文本"}
event: done       {"latency_ms": 128.4}
event: error      {"message": "..."}
```

`citations` 在 `delta` 之前发出，前端可以先渲染引用卡片再逐字打回答。

---

## 设计取舍

**1. 向量存 PG 而不是独立向量库**
业务数据和向量同库同事务，删文档时向量级联删除，没有一致性窗口。`chunks.embedding` 是 `vector(512)`，配 HNSW + `vector_cosine_ops` 索引，SQL 里一句 `ORDER BY embedding <=> :q LIMIT k` 就完成检索。

**2. 数据库用 Docker 而不是本地安装**
`pgvector/pgvector:pg16` 镜像自带扩展，不用自己编译。数据落在命名卷 `rag-postgres-data` 里，`docker rm` 容器也不会丢数据。

**2. 向量维度在启动时校验**
`EMBEDDING_DIM` 和数据库列维度不一致时，插入会在 psycopg 层报晦涩的错误。`init_db()` 用 `format_type()` 读出实际维度并提前比对，给出「改配置」还是「重建表」的具体指引。

**3. 切分用「段落优先 + 句子兜底」**
先按空行切段，段落超长才按句号/问号切句再贪心装箱。短块向后并入下一块（避免出现只有一行标题的孤立片段），相邻块保留自适应重叠并对齐句子边界。

**4. RRF 而不是加权求和**
向量分和 BM25 分不在同一量纲，加权要调参且不稳定。RRF 只看排名：`score = Σ 1/(k + rank)`，无需归一化。

**5. 中文不加 jieba**
字符 bigram 对中文召回接近分词效果，但零依赖、零加载时间，且向量化和 BM25 共用同一套 token，两路口径一致。

**6. 兜底链路是设计的一部分**
没配 Key 时 embedding 降级为本地哈希向量、回答降级为抽取式摘录。这不是偷懒——**RAG 里最容易出问题的是检索而不是生成**，而检索质量恰好可以在没有 LLM 的情况下完整验证。`/api/search` 就是为此存在。

**7. 配置改动必须先试探再落库**
换 embedding 模型会改变向量维度，而 `chunks.embedding` 是固定维度列。所以 `PUT /api/settings` 的顺序是：先把新配置挂到内存 → 实际调一次 embedding 探测维度 → 与现有列比对 → 不一致且已有数据就返回 409 并**整体还原**，不留半套脏配置。界面上会直接出现「重建向量索引」按钮，点一下按新维度重建表并自动重新索引（原始文件还在 `data/uploads`，不用重新上传）。

**8. `auto` 刻意等同于 `mock`**
早期版本里 `auto` 是「有 Key 就用远程 embedding」，结果配个 DeepSeek 的对话 Key 就把向量维度从 512 静默改成 1536，历史数据全废。现在真实向量必须显式选择，维度变化走上面的迁移流程。

**9. Rerank 是可选增强，不是主链路依赖**
放在 RRF 之后，用 query + 候选联合打分纠正「关键词命中但答非所问」。远端重排失败只记 warning 并保留原 RRF 排序；本地 bigram 经常大面积同分，所以用原 RRF 分数做 tie-breaker，避免随机乱序。开启后不改变向量列，也不需要重建索引。

---

## 如果想继续往下做

1. **多轮改写**：结合历史把问题改写成独立 query 再检索
2. **中文全文检索**：装 `zhparser`/`pg_jieba`，把 BM25 也搬进 PG，彻底去掉内存索引
3. **增量更新**：按文档 hash 判断是否需要重新索引
4. **权限**：知识库维度的租户隔离
5. **评估**：固定问题集 + 召回率/命中率指标
