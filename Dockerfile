FROM python:3.12-slim

WORKDIR /app

# 系统依赖：opencv(headless 场景仍需 libGL/libglib)、pdfplumber 字体渲染
RUN apt-get update && apt-get install -y --no-install-recommends \
        libgl1 \
        libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# 依赖层单独缓存（容器/单机使用全功能依赖：含 milvus-lite 与 OCR）
COPY requirements.txt requirements-local.txt ./
RUN pip install -r requirements-local.txt

# 只拷贝后端代码
COPY backend/ ./backend/

# 数据持久化路径（Milvus Lite 本地文件放在挂载卷目录内）
ENV RAG_MILVUS_URI=/app/backend/milvus_demo.db \
    VECTOR_BACKEND=milvus

EXPOSE 8000

# 平台会注入 PORT 环境变量（Railway/Render/Fly），本地未设置则默认 8000
CMD uvicorn backend.app.main:app --host 0.0.0.0 --port ${PORT:-8000}
