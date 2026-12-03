# 部署到 Vercel

## 1. 报错原因

部署日志里最关键的两行是：

```
Installing required dependencies from backend/requirements.txt...
Error: [LAMBDA_SIZE_EXCEEDED] Total bundle size (810.66 MB) exceeds the maximum function size (500 MB)
```

**根因**：Vercel 项目的 **Root Directory 被设成了 `backend`**，所以它安装的是
`backend/requirements.txt`（本地全量依赖，810MB），而不是仓库根目录精简后的那份。
日志里的 `No Python version specified in .python-version` 也是同一原因——
根目录的 `.python-version` 不在该项目的根目录内。

Vercel Python 函数包上限是 **500MB**，并且官方明确说明 **Python 不做 tree-shaking**，
项目内所有文件都会被打进包里。原全量依赖在 macOS 上实测 604MB，Vercel Linux 构建实测
810.66MB：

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

精简依赖实测 **271MB**，远低于上限；Vercel Linux 构建的体积会略大，但仍有充足余量。

## 2. 已做的改动

Vercel 项目无论用哪种 Root Directory 配置，都能直接部署：

| 文件 | 用途 |
| --- | --- |
| `requirements.txt` / `backend/requirements.txt` | 两份 **精简** 依赖（271MB），分别对应两种 Root Directory |
| `requirements-local.txt` / `backend/requirements-local.txt` | 本地与容器 **全功能** 依赖，含 milvus-lite + OCR |
| `app.py` / `backend/index.py` | 两个函数入口，导出 `app` 并挂上 `/api` 前缀归一化 |
| `backend/app/api_prefix.py` | 前缀归一化的唯一实现，两个入口共用 |
| `vercel.json` / `backend/vercel.json` | 函数超时与打包排除规则 |
| `.vercelignore` / `backend/.vercelignore` | 排除 `.venv`、`node_modules`、本地数据库与密钥 |
| `.python-version` / `backend/.python-version` | 固定 Python 3.12 |

代码层面的 Serverless 适配：

| 文件 | 改动 |
| --- | --- |
| `backend/app/main.py` | 存储后端自适应、`/tmp` 上传目录、只读 FS 容错、CORS、`/healthz` 暴露后端信息 |
| `backend/app/milvus_store.py` | 本地文件 URI + 无 milvus-lite 时给出明确报错 |
| `backend/app/parsers.py` | OCR 缺失时优雅降级；`.doc` 在非 macOS 给出可执行提示 |
| `backend/app/tasks.py` | 新增 `run_inline`，Serverless 下导入任务真正能完成 |
| `frontend/src/api.js` | API 基址改为 `VITE_API_BASE`（默认 `/api`） |

**本地开发与容器部署不受影响**：`start.sh` 用根目录 `requirements-local.txt`，
`Dockerfile` 用根目录 `requirements-local.txt`，`backend/Dockerfile` 用 `backend/requirements-local.txt`，
OCR 与 milvus-lite 照常可用。

## 3. 部署步骤

### 3.1 后端

Root Directory 二选一，**当前项目已设为 `backend`，直接重新部署即可**：

- **保持 `backend`（推荐，改动最小）**：Vercel 会读 `backend/requirements.txt`、
  `backend/index.py`、`backend/vercel.json`、`backend/.vercelignore` 和
  `backend/.python-version`，全部已配置好。
- 或者改成**仓库根目录**：会读根目录的 `requirements.txt`、`app.py`、
  `vercel.json`、`.vercelignore`、`.python-version`。

两者行为一致（入口共用 `backend/app/api_prefix.py`），不需要改前端代码。

环境变量在 Settings → Environment Variables 配置（见第 4 节），然后重新 Deploy。
成功后访问 `https://<后端域名>/healthz` 应返回：

```json
{ "status": "ok", "vector_backend": "memory", "persistent": false, "serverless": true }
```

> `persistent: false` 表示用的是内存向量库，实例回收后数据丢失。
> 要持久化请配置远程 Milvus/Zilliz，此时应为 `"vector_backend": "milvus"`。

### 3.2 前端

1. 同一仓库再建一个 Vercel 项目，**Root Directory 选 `frontend`**。
2. Framework Preset 选 **Vite**，Build Command `npm run build`，Output `dist`。
3. 环境变量：`VITE_API_BASE=https://<后端域名>/api`。
4. 后端已开启 CORS（默认 `*`）；如需收紧，设置 `CORS_ORIGINS=https://<前端域名>`。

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

> Vercel 代码目录只读，`config.json` 不会上传也无法写入，`/config` 保存接口会返回
> 409 并提示改用环境变量。读取接口仍可用。

## 5. 能力对照

| 能力 | 本地 / 容器 | Vercel | 说明 |
| --- | :---: | :---: | --- |
| PDF 正文 + 表格解析 | ✅ | ✅ | pdfplumber |
| DOCX 段落 + 表格解析 | ✅ | ✅ | python-docx |
| TXT / MD | ✅ | ✅ | |
| 扫描件 PDF OCR | ✅ | ❌ | 需 rapidocr-onnxruntime，约 220MB |
| `.doc` 老式格式 | ✅ | ❌ | 依赖 macOS textutil，会提示另存为 docx |
| milvus-lite 本地持久化 | ✅ | ❌ | 无持久磁盘 |
| 远程 Milvus / Zilliz | ✅ | ✅ | 配置 `RAG_MILVUS_URI` |
| 异步导入任务 | ✅ | ⚠️ | 改为请求内同步执行，受 60s 限制 |
| 分片上传 | ✅ | ⚠️ | 函数请求体上限 4.5MB，`/tmp` 实例间不共享 |
| 在线修改 API 配置 | ✅ | ❌ | 只读文件系统，改用环境变量 |

## 6. 如果仍然超限

按收益从大到小：

1. 从 `requirements.txt` / `backend/requirements.txt` 去掉 `pymilvus`
   （连带 pandas/grpc/cryptography，约 150MB），设 `VECTOR_BACKEND=memory`。
2. 确认 `.vercelignore` 生效（构建日志会打印上传文件数）。
3. 开启 [Large Functions](https://vercel.com/docs/functions/limitations#large-functions-beta)
   （Python 包上限可到 5GB，beta）。

## 7. 更合适的部署方式

本项目的核心是**有状态的 RAG**：向量库要持久化、导入任务要跑几十秒到几分钟、
要支持 50MB 大文件上传——这三点都和 Serverless 的执行模型冲突。

长期建议用仓库里现成的 `Dockerfile` 部署到容器平台（Railway / Render / Fly / 自建服务器）：

```bash
docker build -t rag-backend backend/
docker run -d --name rag-backend -p 8000:8000 -v rag-data:/data \
  --env-file .env rag-backend
```

Vercel 更适合放前端，以及把后端当作「无状态 API + 远程向量库」来用。
