# RAG 知识库项目长期约定

## 项目定位
- 这是**简单演示项目**，不是生产系统。用户明确表示「不需要太复杂的方案，一般的使用就可以了」。
- 方案以保持简单为优先：不做多租户、RBAC、评测平台、分片上传、Daemon 常驻 Worker。
- 但用户明确要求保留四项能力：**扫描件 OCR、异步导入、向量持久化、混合检索与重排**。
- 部署目标：Vercel。曾因依赖 810MB 超过 Vercel 500MB 函数包上限而失败。

## 落地技术路线（2026-12-03 最终澄清）
- API 用 Vercel Container Runtime（Dockerfile），避开 Python 函数 500MB 包限制，装得下 OCR 依赖。
- 前端 + 后端用 Vercel Services 放同一项目，`/api/*` 走后端。
- 前端必须是 **React + Vite + Ant Design**（不要纯静态 HTML）；本地 `/api` 由 Vite proxy 到 8000。
- 异步导入**不能**靠 Vercel Queues 在容器运行时实现：push consumer 是 Vercel Function，不会向常驻容器推消息，
  `pyproject.toml` 的 `[[tool.vercel.subscribers]]` 对 container runtime 不生效。容器部署用 `INGEST_MODE=inline`。
- 持久化 + 混合检索用 **Neon Postgres + pgvector + tsvector + RRF 融合**，一份库解决。
- 重排默认调用外部 Rerank API（Voyage/Cohere），可选容器内 bge-reranker。
- 文件直接 POST 到 API（< Vercel 4.5MB 请求体限制），不引入 Blob。
- 配置全部走环境变量，不写 config.json（Vercel 只读）。
- 不支持老式 .doc；不做分片上传。

## 本地 Embedding（2026-12-04）
- 本地开发可用 `./embedding/start.sh` 启动 `BAAI/bge-small-zh-v1.5`，OpenAI 兼容 `/v1/embeddings`，默认端口 **8081**（8080 已被 nginx 占用），输出 **512 维**。
- 对应配置：`ARK_EMBEDDING_BASE_URL=http://127.0.0.1:8081/v1`、`ARK_EMBEDDING_MODEL=BAAI/bge-small-zh-v1.5`、`EMBEDDING_DIM=512`、`EMBEDDING_USE_INPUT_TYPE=true`。
- BGE 检索场景 query 加中文指令、document 不加；`EMBEDDING_USE_INPUT_TYPE` 默认 false 以兼容 OpenAI 风格服务。
- Vercel 部署可用 `https://mac-mini.tail1dd1c.ts.net/embedding/v1`（Tailscale Funnel 转发到本机 8081），
  前提是本机常开 `./embedding/start.sh` 且 Funnel 规则存在。该规则**不持久**，重启后可能只剩 `/agent2api`，
  需要重跑 `tailscale funnel --bg --set-path /embedding http://127.0.0.1:8081`。
- 想彻底解耦就换托管 Embedding（Voyage `voyage-4-lite` 1024 维 / OpenAI `text-embedding-3-small` 1536 维），
  换模型必须同步改 `EMBEDDING_DIM` 并重建 `chunks` 表（`vector(N)` 不会自动迁移）。
- `embedding/` 与 `.venv-embedding/` 已排除出 Vercel 上传。

## Vercel 部署约定（2026-12-04）
- 生产环境变量写在 `.env.remote`，但 **Vercel 不读这个文件**；用 `scripts/vercel-env.sh` 调
  `vercel env add --value --force` 同步到项目（支持 `--dry-run` / `--env`）。
- 脚本会拒绝指向 `127.0.0.1` / `localhost` / 占位符的 `DATABASE_URL`，跳过空值，
  `*KEY*/*TOKEN*/*SECRET*/*PASSWORD*` 按 Secret 存储。
- `.env.remote` 已加入 `.gitignore`（`.env.*` + `!.env.example`）与两个 `.dockerignore`，禁止提交或打进镜像。
- **Vercel 项目 Root Directory 必须留空（仓库根）**。填 `backend` 会让 `vercel.json` 的 `services` 失效，
  且会重复触发早期的 500MB 函数包问题。
- `vercel.json` 的 container service 需要 `entrypoint` 指向相对 `root` 的 Dockerfile（当前 `"entrypoint": "Dockerfile"`），
  容器监听端口默认 80，可用 `PORT` 覆盖。
- **Dockerfile 必须保留 `backend/` 包层级**：`main.py` 用相对导入 `from . import ...`，
  写成 `COPY . .` + `uvicorn main:app` 会在容器启动时报 `attempted relative import`。
  正确写法：`COPY . /app/backend` + `ENV PYTHONPATH=/app` + `uvicorn backend.main:app`。

## 配置文件切换（2026-12-04）
- 用环境变量 `APP_ENV` 选档位：`local`(默认)→`.env`、`remote`/`staging`→`.env.remote`、
  `production`/`prod`→`.env.production`、其他值→`.env.<APP_ENV>`。
- 优先级：`--env-file` > `ENV_FILE` > `APP_ENV` > 默认 `.env`；单个变量可临时覆盖（`INGEST_MODE=inline ./start.sh`）。
- `start.sh` 与 `embedding/start.sh` 用同一套映射；启动打印 `[profile ] APP_ENV=local -> .env`。
- `APP_ENV` 映射的文件缺失时 `start.sh` 直接报错并列出可用文件；`ENV_FILE` 显式指定但缺失只警告
  （Vercel 上没文件是正常的，环境变量由平台注入）。
- `.env` 本地（Docker 5432 + 本地 8081），`.env.remote` Vercel（Neon + Funnel），`.env.example` 模板。
- `embedding/start.sh` **不要**再自动执行 `tailscale funnel`，历史上那行 `--bg 8001` 会覆盖并清空 `/embedding` 路由。
- 写 shell 时注意：`$VAR` 紧跟中文全角标点（`（`、`，`、`）`）会被 bash 并入变量名导致 unbound variable，
  一律写成 `${VAR}`。

- Neon 首次使用要执行 `CREATE EXTENSION IF NOT EXISTS vector;`；`/healthz` 返回 `PgStore` 才算配好。


## 本地数据库（2026-12-04）
- 本地持久化用 Docker 容器 `rag-postgres`：`pgvector/pgvector:pg16`，用户 `rag` / 密码 `ragpass` / 库 `ragdemo`，端口 5432，数据卷 `rag-pgdata`。
- DSN：`postgresql://rag:ragpass@127.0.0.1:5432/ragdemo`；`db.py` 的 `_normalize_dsn()` 会把 `postgres://`、`postgresql://` 统一改写为 `postgresql+psycopg://`（项目只装 psycopg3，无 psycopg2）。
- 容器未启动时后端自动降级 `MemoryStore`（重启丢数据），`/healthz` 的 `store` 字段可判断：`PgStore` / `MemoryStore`。
- `start.sh` 检测到 `.env` 指向本地 5432 但端口未监听时会打印 `docker start rag-postgres` 提示。
- Vercel 部署不能复用本地 DSN，必须换成 Neon 连接串。

## 本地启动约定（2026-12-04）
- 不依赖 `uv`。`start.sh` 与 `embedding/start.sh` 统一使用 `python3 -m venv` + `python -m pip`，默认清华 PyPI 镜像，可用 `PIP_INDEX_URL` 覆盖。
- 失效的 `.venv`（如 python 软链指向不存在的 uv Python）会自动备份为 `.venv.broken-<时间戳>` 后重建。
- `rapidocr-onnxruntime` 用 `>=1.2,<1.3`；PyPI 最高 1.2.3，没有 1.4+。
- Vercel Queue 的 Python 导入路径是 `vercel.queue`，不是 `vercel_queue`。

## 设计文档
- `docs/RAG-DEMO-PLAN.md`：**当前采用的方案**（含四项能力，中间档）
- `docs/RAG-REDESIGN.md`：完整生产级设计（14 模块、评测、迁移路线）——用户明确不按此实现
- `docs/VERCEL-FEASIBILITY.md`：Vercel 限制核对
