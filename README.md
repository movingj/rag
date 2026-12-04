# RAG 知识库演示

一个精简的 RAG 演示项目：FastAPI 后端 + React 前端，支持扫描件 OCR、异步导入、向量持久化和混合检索与重排。

## 本地启动

### 1. 启动本地 BGE Embedding 服务（本地开发推荐）

```bash
./embedding/start.sh
```

首次启动会下载 `BAAI/bge-small-zh-v1.5` 和 torch，并自动创建 `.venv-embedding`。
服务地址：<http://127.0.0.1:8081/v1/embeddings>，健康检查：<http://127.0.0.1:8081/healthz>。

模型输出 **512 维**。服务会校验 `Authorization: Bearer $ARK_EMBEDDING_API_KEY`（启动脚本自动从 `.env` 读取），`/healthz`、`/docs` 放行；key 留空则不校验，仅建议本机直连时使用。

脚本会自动检测本地模型缓存：已缓存则离线加载（避免代理把 HuggingFace 请求劫持成 502）；首次运行自动走 `hf-mirror` 镜像下载。如需强制重新下载：

```bash
HF_HUB_OFFLINE=0 HF_ENDPOINT=https://hf-mirror.com ./embedding/start.sh
```

### 2. 启动本地 Postgres（Docker，用于持久化）

不启动也能跑（会自动降级内存库，重启丢数据）。需要持久化时：

```bash
docker run -d --name rag-postgres \
  -e POSTGRES_USER=rag -e POSTGRES_PASSWORD=ragpass -e POSTGRES_DB=ragdemo \
  -p 5432:5432 -v rag-pgdata:/var/lib/postgresql/data \
  pgvector/pgvector:pg16
```

容器已创建过的话，之后只需 `docker start rag-postgres` / `docker stop rag-postgres`。
表结构由后端首次连接时自动创建：`vector` 扩展、`documents`、`chunks(embedding vector(512), tsv)`，以及 HNSW 与 GIN 索引。

### 3. 复制 `.env.example` 为 `.env`，关键配置如下

```txt
DATABASE_URL=postgresql://rag:ragpass@127.0.0.1:5432/ragdemo
ARK_EMBEDDING_BASE_URL=http://127.0.0.1:8081/v1
ARK_EMBEDDING_API_KEY=local
ARK_EMBEDDING_MODEL=BAAI/bge-small-zh-v1.5
EMBEDDING_DIM=512
EMBEDDING_USE_INPUT_TYPE=true
```

`EMBEDDING_USE_INPUT_TYPE=true` 会让后端在检索时给 BGE 的 query 加检索指令，文档入库则不加。

### 4. 启动后端与前端

```bash
./start.sh
```

后端地址：<http://localhost:8000>（接口文档 `/docs`）。
前端地址：<http://localhost:5173>（React + Vite + Ant Design，`/api` 由 Vite 代理到后端）。

`/healthz` 返回 `"store":"PgStore"` 表示已连上 Postgres；返回 `"store":"MemoryStore"` 表示降级内存库，重启后数据丢失。`DATABASE_URL` 支持 `postgres://` 与 `postgresql://` 写法，后端会统一改用 psycopg3 驱动。本地回环地址已自动加入 `NO_PROXY`，避免代理劫持本机服务调用。

后端依赖安装：`.venv/bin/python -m pip install -r requirements.txt`（`start.sh` 会自动检查并用 pip 安装，不再依赖 uv）。

## 切换配置文件

配置由环境变量 `APP_ENV` 决定，`start.sh` 与后端 `settings.py` 用同一套映射：

| `APP_ENV` | 加载文件 | 典型用途 |
| --- | --- | --- |
| `local`（默认） | `.env` | 本地 Docker Postgres + 本地 BGE |
| `remote` / `staging` | `.env.remote` | 远程/预发（Neon + Funnel） |
| `production` / `prod` | `.env.production` | 生产（Vercel 上不建文件，靠平台注入） |
| 其他值 | `.env.<APP_ENV>` | 自定义档位 |

```bash
./start.sh                            # local → .env
APP_ENV=remote ./start.sh             # → .env.remote

APP_ENV=remote ./embedding/start.sh   # 取同一份文件的鉴权 key
```

**优先级：`--env-file` > `ENV_FILE` > `APP_ENV` > 默认 `.env`。**

- `ENV_FILE=.env.remote` 可直接指定文件名，跳过档位映射
- `--env-file <path>` 只影响这一次启动
- 单个变量临时覆盖不用改文件：`INGEST_MODE=inline ./start.sh`（进程环境变量优先于文件）

启动时会打印实际加载的文件，便于确认：

```
[profile ] APP_ENV=remote -> .env.remote
```

文件不存在时的行为：`APP_ENV` 映射出来的文件缺失会**直接报错并列出可用文件**；`ENV_FILE` 显式指定但缺失会**打印警告**后继续用进程环境变量（Vercel 上没有文件是正常的）。

> 切到 `.env.remote` 在本地跑时，`DATABASE_URL` 指向 Neon 占位符，`create_store()` 会识别为占位符并降级 `MemoryStore`，`/healthz` 显示 `MemoryStore` 是预期行为。

## 环境变量

复制 `.env.example` 并填写：

- `DATABASE_URL`：Postgres 连接串（含 pgvector 扩展）
- `EMBEDDING_DIM`：向量维度；本地 BGE-small-zh-v1.5 必须是 `512`
- `ARK_CHAT_*` / `ARK_EMBEDDING_*`：OpenAI 兼容的对话与向量模型
- `EMBEDDING_USE_INPUT_TYPE`：BGE / Voyage 设 `true`，OpenAI 风格服务设 `false`
- `RERANK_*`：可选重排 API
- `INGEST_MODE`：`queue`（投递 Vercel Queues）或 `inline`（请求内处理，容器运行时用）
- `QUEUE_TOPIC`：Vercel Queues 主题名

## 接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/healthz` | 健康检查 |
| POST | `/ingest` | 写入文本 |
| POST | `/ingest/file` | 同步导入文件（≤4MB） |
| POST | `/imports` | 异步导入，返回 `task_id` |
| GET | `/imports/{task_id}` | 查询导入进度 |
| POST | `/query` | RAG 问答 |
| GET | `/retrieve` | 混合检索 + 重排 |
| GET | `/documents` | 文档列表 |
| DELETE | `/documents/{id}` | 删除文档 |
| GET | `/stats` | 统计 |

## Vercel 部署

`vercel.json` 使用 Services：前端 Vite 站点 + 后端容器镜像，`/api/*` 转发到后端容器。

### 1. 先改三个必须项

| 项 | 说明 |
| --- | --- |
| **Root Directory** | Vercel 项目设置里必须留空（仓库根）。填 `backend` 会让 `services` 配置失效。 |
| **`DATABASE_URL`** | 必须是公网 Postgres（Neon）。`127.0.0.1` 在容器里指向容器自身，连不上。 |
| **`INGEST_MODE`** | 设为 `inline`。容器运行时下 Vercel Queues 的 push 消费者是函数，不会向容器推消息。 |

Neon 首次使用需要启用扩展：

```sql
CREATE EXTENSION IF NOT EXISTS vector;
```

### 2. 填 `.env.remote`

`vercel.json` 里没有环境变量，全部来自项目设置。生产配置写在 `.env.remote`（已加入 `.gitignore`，不会提交）：

```dotenv
DATABASE_URL=postgresql://user:password@ep-xxx.region.aws.neon.tech/neondb?sslmode=require
EMBEDDING_DIM=512
ARK_EMBEDDING_BASE_URL=https://mac-mini.tail1dd1c.ts.net/embedding/v1
ARK_EMBEDDING_API_KEY=local
ARK_EMBEDDING_MODEL=BAAI/bge-small-zh-v1.5
EMBEDDING_USE_INPUT_TYPE=true
INGEST_MODE=inline
```

### 3. 同步到 Vercel

Vercel 不读 `.env.remote`，要用 CLI 推成项目环境变量：

```bash
npm i -g vercel      # 首次
vercel link          # 关联项目

./scripts/vercel-env.sh --dry-run   # 先看会推哪些键
./scripts/vercel-env.sh             # 推到 production + preview
```

脚本会拦下指向 `127.0.0.1` / `localhost` 的 `DATABASE_URL`，跳过空值，含 `KEY`/`TOKEN`/`SECRET` 的变量按 Secret 存储。也可以在 Dashboard → Settings → Environment Variables 手工配同样的键。

### 4. 部署

推 Git 触发构建（推荐），或本地直发：

```bash
vercel --prod
```

后端首次构建要装 OCR 依赖，镜像较大，冷启动偏慢。

### 5. 验证

```bash
curl -sS https://<your-app>.vercel.app/api/healthz
# {"status":"ok","store":"PgStore","ocr":true}

curl -sS -X POST https://<your-app>.vercel.app/api/ingest \
  -H 'Content-Type: application/json' \
  -d '{"texts":["部署验证文本"]}'

curl -sS -G https://<your-app>.vercel.app/api/retrieve \
  --data-urlencode 'q=部署验证' --data-urlencode 'top_k=1'
```

`"store":"MemoryStore"` 说明 `DATABASE_URL` 没生效，数据会随实例回收丢失。

### 部署时的已知限制

- **请求体 4.5MB**：`MAX_FILE_BYTES` 已限制到 4MB，大文件需要拆分或改用对象存储直传。
- **容器无状态**：文件只存 Postgres 的 `bytea`，不要写本地磁盘。
- **Embedding 依赖本机**：`.env.remote` 里指向 Tailscale Funnel 时，本机必须常开 `./embedding/start.sh` 且 Funnel 规则存在（`tailscale funnel status` 能看到 `/embedding`）。Funnel 规则丢失会导致线上 404。想彻底解耦，把 Embedding 换成 Voyage / OpenAI 托管服务。
- **异步导入**：`INGEST_MODE=inline` 下 `/imports` 在请求内完成，语义上不再是异步；文件小（几 MB 内）通常几秒返回。

详细方案见 `docs/RAG-DEMO-PLAN.md`。
