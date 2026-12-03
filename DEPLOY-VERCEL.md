# 部署到 Vercel

## 1. 报错原因

Vercel 的 Python 函数包上限是 **500MB**（未启用 Large Functions 时），并且官方明确说明
**Python 不做 tree-shaking**——项目里所有文件都会被打进函数包。

原 `requirements.txt` 装完实测 **604MB**，直接超限：

| 依赖 | 体积 | 被谁引入 |
| --- | ---: | --- |
| `pyarrow` | 130M | milvus-lite |
| `opencv-python` | 119M | rapidocr-onnxruntime |
| `onnxruntime` | 75M | rapidocr-onnxruntime |
| `pandas` | 58M | pymilvus / milvus-lite |
| `grpcio` | 41M | pymilvus |
| `numpy` | 24M | 直接依赖 |
| `faiss-cpu` | 20M | milvus-lite |
| `lxml` | 19M | python-docx |
| `rapidocr-onnxruntime` | 16M | 直接依赖 |
| `Pillow` | 12M | pdfplumber |
| `cryptography` | 11M | pymilvus |

另外 `.venv`（604MB）与 `frontend/node_modules`（180MB）如果不排除，上传阶段就会失败。

## 2. 已做的改动

| 文件 | 改动 | 作用 |
| --- | --- | --- |
| `requirements.txt` | 只保留运行时核心依赖，移除 `milvus-lite`、`rapidocr-onnxruntime`、`uvicorn[standard]` | 函数包 604MB → **271MB** |
| `requirements-local.txt` | 新增，`-r requirements.txt` + 本地专用依赖 | 本地/容器保持全功能 |
| `backend/requirements.txt` | 同步为容器全功能依赖 | Docker 构建不受影响 |
| `app.py` | 新增 Vercel 入口，导出 `app` | Vercel 识别 FastAPI 应用 |
| `vercel.json` | 新增，函数内存/超时 + 打包排除规则 | 控制包体与运行参数 |
| `.vercelignore` | 新增，排除 `.venv`、`node_modules`、本地数据库、`config.json` | 避免超限与密钥泄漏 |
| `.python-version` | 固定 3.12 | 与 Vercel 运行时一致 |
| `backend/app/main.py` | 存储后端自适应、`/tmp` 上传目录、只读 FS 容错、CORS、`/healthz` 暴露后端信息 | Serverless 下可正常启动 |
| `backend/app/milvus_store.py` | 本地文件 URI + 无 milvus-lite 时给出明确报错 | 不再抛难懂的 ImportError |
| `backend/app/parsers.py` | OCR 缺失时优雅降级；`.doc` 在非 macOS 给出可执行提示 | 不再 500 |
| `backend/app/tasks.py` | 新增 `run_inline` | Serverless 下导入任务真正能完成 |
| `frontend/src/api.js` | API 基址改为 `VITE_API_BASE`（默认 `/api`） | 前后端可分开部署 |

## 3. 部署步骤

### 3.1 后端（Vercel 项目一）

1. 仓库导入 Vercel，**Root Directory 保持仓库根目录**。
2. Framework Preset 会自动识别为 **FastAPI**（因为根目录有 `app.py` 且 `requirements.txt` 含 fastapi）。
3. 在 Settings → Environment Variables 配置（见下表），至少要有 chat / embedding 两组。
4. Deploy。构建完成后访问 `https://<后端域名>/healthz` 应返回：

```json
{ "status": "ok", "vector_backend": "memory", "persistent": false, "serverless": true }
```

> `persistent: false` 说明当前用的是内存向量库，实例回收后数据丢失。
> 想持久化请配置远程 Milvus / Zilliz（见下表），此时应为 `"vector_backend": "milvus"`。

### 3.2 前端（Vercel 项目二）

1. 同一仓库再建一个 Vercel 项目，**Root Directory 选 `frontend`**。
2. Framework Preset 选 **Vite**，Build Command `npm run build`，Output `dist`。
3. 环境变量：`VITE_API_BASE=https://<后端域名>/api`。
4. 后端已开启 CORS（默认 `*`），如需收紧，在后端设置 `CORS_ORIGINS=https://<前端域名>`。

## 4. 环境变量

| 变量 | 必填 | 说明 |
| --- | --- | --- |
| `ARK_CHAT_BASE_URL` | 是 | 对话模型 base_url |
| `ARK_CHAT_API_KEY` | 是 | 对话模型密钥 |
| `ARK_CHAT_MODEL` | 是 | 对话模型名 |
| `ARK_EMBEDDING_BASE_URL` | 是 | 向量化模型 base_url |
| `ARK_EMBEDDING_API_KEY` | 是 | 向量化模型密钥 |
| `ARK_EMBEDDING_MODEL` | 是 | 向量化模型名 |
| `ARK_EMBEDDING_RPM` / `ARK_EMBEDDING_TPM` | 否 | 限速，如 `3` / `10000` |
| `VECTOR_BACKEND` | 否 | `milvus` 或 `memory`；不填时按是否配置 `RAG_MILVUS_URI` 推断 |
| `RAG_MILVUS_URI` | 否 | 远程 Milvus/Zilliz 地址，如 `https://xxx.zillizcloud.com` |
| `MILVUS_TOKEN` | 否 | Zilliz Cloud 的 API Key |
| `CORS_ORIGINS` | 否 | 允许的前端来源，逗号分隔，默认 `*` |

> Vercel 的代码目录是只读的，`config.json` 不会被上传也无法写入，
> 因此 `/config` 的保存接口会返回 409 并提示改用环境变量。读取接口仍可用。

## 5. 能力对照

| 能力 | 本地 / 容器 | Vercel | 说明 |
| --- | :---: | :---: | --- |
| PDF 正文 + 表格解析 | ✅ | ✅ | pdfplumber |
| DOCX 段落 + 表格解析 | ✅ | ✅ | python-docx |
| TXT / MD | ✅ | ✅ | |
| 扫描件 PDF OCR | ✅ | ❌ | 需 `rapidocr-onnxruntime`，约 220MB |
| `.doc` 老式格式 | ✅ | ❌ | 依赖 macOS `textutil`，会提示另存为 docx |
| milvus-lite 本地持久化 | ✅ | ❌ | 无持久磁盘 |
| 远程 Milvus / Zilliz | ✅ | ✅ | 配置 `RAG_MILVUS_URI` |
| 异步导入任务 | ✅ | ⚠️ | 改为请求内同步执行，受 60s 限制 |
| 分片上传 | ✅ | ⚠️ | 函数请求体上限 4.5MB，且 `/tmp` 实例间不共享 |
| 在线修改 API 配置 | ✅ | ❌ | 只读文件系统，改用环境变量 |

## 6. 如果仍然超限

按收益从大到小：

1. **去掉 `pymilvus`**（连带 pandas/grpc/cryptography，约 150MB），设 `VECTOR_BACKEND=memory`。
   包体可降到约 120MB，但只能演示、数据不持久。
2. 确认 `.vercelignore` 生效（Vercel 构建日志里会打印上传文件数）。
3. 开启 [Large Functions](https://vercel.com/docs/functions/limitations#large-functions-beta)（Python 包上限可到 5GB，beta）。

## 7. 更合适的部署方式

本项目的核心是**有状态的 RAG**：向量库要持久化、导入任务要跑几十秒到几分钟、
要支持 50MB 大文件上传——这三点都和 Serverless 的执行模型冲突。

如果这是长期使用的服务，建议用仓库里现成的 `Dockerfile` 部署到容器平台
（Railway / Render / Fly.io / 自建服务器），只需挂一个持久卷：

```bash
docker build -t rag-demo .
docker run -p 8000:8000 -v rag_data:/app/backend --env-file .env rag-demo
```

Vercel 更适合放前端，以及把后端当作「无状态 API + 远程向量库」来用。
