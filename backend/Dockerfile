# 后端 FastAPI（RAG Demo）专用镜像
# 构建上下文为 backend/ 目录，backend 即镜像内应用根目录 /app
# 本地构建：docker build -t rag-backend backend/
# 运行示例：
#   docker run -d --name rag-backend -p 8000:8000 \
#     -v rag-data:/data -v rag-uploads:/app/uploads \
#     -e ARK_CHAT_BASE_URL=... -e ARK_CHAT_API_KEY=... -e ARK_CHAT_MODEL=... \
#     -e ARK_EMBEDDING_BASE_URL=... -e ARK_EMBEDDING_API_KEY=... -e ARK_EMBEDDING_MODEL=... \
#     rag-backend
# 注意：config.json 含 API 密钥，不打进镜像；密钥请用 ARK_* 环境变量注入。
#       若需要通过前端 /config 页面持久化配置，可把宿主机可写文件挂载到
#       /app/config.json（容器以 UID 10001 运行，需保证宿主机文件可写）。

FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    VECTOR_BACKEND=milvus \
    RAG_MILVUS_URI=/data/milvus_demo.db

WORKDIR /app

# opencv(OCR) 需要 libGL / libglib，onnxruntime 需要 libgomp
RUN apt-get update && apt-get install -y --no-install-recommends \
        libgl1 \
        libglib2.0-0 \
        libgomp1 \
    && rm -rf /var/lib/apt/lists/*

# 依赖层单独缓存（requirements-local.txt 含 milvus-lite 与 OCR，仅容器/单机使用）
COPY requirements.txt requirements-local.txt /tmp/
RUN pip install -r /tmp/requirements-local.txt && rm /tmp/requirements.txt /tmp/requirements-local.txt

# backend 目录整体作为应用根目录；config.json / 本地数据库 / 日志 / 上传文件由 .dockerignore 排除
COPY . .

# 预置空配置模板：环境变量优先，密钥不落镜像层；/data 存 Milvus Lite 数据
RUN printf '%s\n' '{"chat":{"base_url":"","api_key":"","model":""},"embedding":{"base_url":"","api_key":"","model":""}}' > config.json \
    && mkdir -p /data uploads \
    && useradd --create-home --uid 10001 appuser \
    && chown -R appuser:appuser /app /data

USER appuser

VOLUME ["/data", "/app/uploads"]

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request, os; urllib.request.urlopen('http://127.0.0.1:' + os.getenv('PORT', '8000') + '/healthz', timeout=3)" || exit 1

# 平台注入 PORT 时跟随，本地默认 8000
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port \"${PORT:-8000}\""]
