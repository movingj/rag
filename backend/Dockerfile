# RAG 演示后端：容器镜像运行，可容纳 OCR 与重排依赖。
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=80 \
    PYTHONPATH=/app

# OCR 依赖 opencv 需要 libGL / libglib，onnxruntime 需要 libgomp
RUN apt-get update && apt-get install -y --no-install-recommends \
        libgl1 \
        libglib2.0-0 \
        libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt /tmp/requirements.txt
RUN pip install -r /tmp/requirements.txt && rm /tmp/requirements.txt

# 保留 backend/ 包层级：main.py 使用相对导入（from . import ...），
# 直接放到 /app 顶层会报 attempted relative import with no known parent package。
COPY . /app/backend

EXPOSE 80

CMD ["sh", "-c", "exec uvicorn backend.main:app --host 0.0.0.0 --port \"${PORT:-80}\""]
