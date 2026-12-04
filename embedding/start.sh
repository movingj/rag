#!/usr/bin/env bash
# 启动本地 BGE Embedding 服务（OpenAI 兼容接口）。
# 用法：./embedding/start.sh        启动（Ctrl+C 停止）
#       ./embedding/start.sh stop   停止
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
SERVICE_DIR="$ROOT_DIR/embedding"
VENV_DIR="$ROOT_DIR/.venv-embedding"
LOG_DIR="$ROOT_DIR/logs"
PID_FILE="$LOG_DIR/embedding.pid"
LOG_FILE="$LOG_DIR/embedding.log"
HOST="${EMBEDDING_HOST:-127.0.0.1}"
PORT="${EMBEDDING_PORT:-8081}"
MODEL_NAME="${EMBEDDING_MODEL:-BAAI/bge-small-zh-v1.5}"
CACHE_DIR="$HOME/.cache/huggingface/hub/models--${MODEL_NAME//\//--}"

# 鉴权 key：优先用已导出的 EMBEDDING_API_KEY，否则按 APP_ENV 读对应配置文件
#   APP_ENV=local（默认）→ .env；remote → .env.remote；production → .env.production
APP_ENV="${APP_ENV:-local}"
case "$APP_ENV" in
  local|dev|development) PROFILE_FILE=".env" ;;
  remote|staging)        PROFILE_FILE=".env.remote" ;;
  prod|production)       PROFILE_FILE=".env.production" ;;
  *)                     PROFILE_FILE=".env.$APP_ENV" ;;
esac
ENV_FILE="${ENV_FILE:-$PROFILE_FILE}"
ENV_PATH="$ENV_FILE"
case "$ENV_PATH" in
  /*) ;;
  *) ENV_PATH="$ROOT_DIR/$ENV_PATH" ;;
esac
if [ -z "${EMBEDDING_API_KEY:-}" ] && [ -f "$ENV_PATH" ]; then
  EMBEDDING_API_KEY="$(grep -E '^ARK_EMBEDDING_API_KEY=' "$ENV_PATH" 2>/dev/null | tail -1 | cut -d= -f2- | tr -d '\r"' || true)"
  EMBEDDING_API_KEY="$(printf '%s' "$EMBEDDING_API_KEY" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//')"
fi
export EMBEDDING_API_KEY="${EMBEDDING_API_KEY:-}"

# 模型已缓存时强制离线，避免代理把 HuggingFace 请求劫持成 502；
# 首次运行时走 hf-mirror 镜像，并把相关域名排除出代理。
if [ -d "$CACHE_DIR" ]; then
  export HF_HUB_OFFLINE="${HF_HUB_OFFLINE:-1}"
else
  export HF_ENDPOINT="${HF_ENDPOINT:-https://hf-mirror.com}"
  export NO_PROXY="${NO_PROXY:+$NO_PROXY,}hf-mirror.com,huggingface.co,cdn-lfs.huggingface.co"
  echo "[init] 首次运行需下载模型，镜像：$HF_ENDPOINT"
fi

mkdir -p "$LOG_DIR"

stop_service() {
  if [ -f "$PID_FILE" ]; then
    kill "$(cat "$PID_FILE")" 2>/dev/null || true
    rm -f "$PID_FILE"
  fi
  pkill -f "uvicorn server:app" 2>/dev/null || true
  echo "本地 Embedding 服务已停止"
}

if [ "${1:-}" = "stop" ]; then
  stop_service
  exit 0
fi

if lsof -nP -tiTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  echo "错误：端口 $PORT 已被占用。先运行 ./embedding/start.sh stop 再启动。"
  exit 1
fi

if [ ! -d "$VENV_DIR" ]; then
  echo "[init] 创建 Embedding 虚拟环境..."
  "${PYTHON_BIN:-python3}" -m venv "$VENV_DIR"
fi
if ! "$VENV_DIR/bin/python" -c "import fastapi, uvicorn, sentence_transformers" 2>/dev/null; then
  echo "[init] 安装 Embedding 依赖（首次会下载 torch，请稍候）..."
  PIP_INDEX_URL="${PIP_INDEX_URL:-https://pypi.tuna.tsinghua.edu.cn/simple}" \
    "$VENV_DIR/bin/python" -m pip install -r "$SERVICE_DIR/requirements.txt"
fi

echo "[embedding] http://$HOST:$PORT/v1/embeddings"
echo "[healthz   ] http://$HOST:$PORT/healthz"
echo "[model     ] ${EMBEDDING_MODEL:-BAAI/bge-small-zh-v1.5} (${EMBEDDING_DIM:-512} 维)"
if [ -n "$EMBEDDING_API_KEY" ]; then
  echo "[auth      ] Bearer 鉴权已启用"
else
  echo "[auth      ] 未设置 key，接口无鉴权（公网暴露时请设置 ARK_EMBEDDING_API_KEY）"
fi
echo "日志：${LOG_FILE}，Ctrl+C 停止"
echo "提示：如需重新下载模型，设 HF_HUB_OFFLINE=0 HF_ENDPOINT=https://hf-mirror.com"
echo "提示：公网访问需手动配置 Funnel（脚本不再自动改动）："
echo "      tailscale funnel --bg --set-path /embedding http://127.0.0.1:$PORT"

cd "$SERVICE_DIR"
TOKENIZERS_PARALLELISM=false "$VENV_DIR/bin/python" -m uvicorn server:app \
  --host "$HOST" --port "$PORT" >"$LOG_FILE" 2>&1 &
PID=$!
echo "$PID" > "$PID_FILE"

trap stop_service INT TERM
while kill -0 "$PID" 2>/dev/null; do
  sleep 2
done
echo "检测到 Embedding 服务异常退出，最近日志："
tail -20 "$LOG_FILE" || true
stop_service
