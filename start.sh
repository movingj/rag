#!/usr/bin/env bash
# 一键启动 RAG demo：后端 FastAPI(8000) + 前端 Vite(5173)
# 用法：./start.sh                              使用默认 .env
#       ./start.sh --env-file .env.remote       切换到远程配置
#       ENV_FILE=.env.remote ./start.sh         同上
#       ./start.sh stop                         停止
set -euo pipefail

cd "$(dirname "$0")"

# ---- 配置文件选择：--env-file > ENV_FILE > APP_ENV 映射 > .env ----
#   APP_ENV=local（默认） → .env
#   APP_ENV=remote        → .env.remote
#   APP_ENV=production    → .env.production
APP_ENV="${APP_ENV:-local}"
export APP_ENV

case "$APP_ENV" in
  local|dev|development) PROFILE_FILE=".env" ;;
  remote|staging)        PROFILE_FILE=".env.remote" ;;
  prod|production)       PROFILE_FILE=".env.production" ;;
  *)                     PROFILE_FILE=".env.$APP_ENV" ;;
esac

ENV_FILE="${ENV_FILE:-$PROFILE_FILE}"
if [ "${1:-}" = "-f" ] || [ "${1:-}" = "--env-file" ]; then
  ENV_FILE="${2:-}"
  if [ -z "$ENV_FILE" ]; then
    echo "错误：--env-file 需要指定文件路径，例如 --env-file .env.remote"
    exit 1
  fi
  shift 2
fi
export ENV_FILE

# 本机回环地址不走代理，避免后端调用本地 Embedding 服务时被代理劫持
export NO_PROXY="${NO_PROXY:+$NO_PROXY,}127.0.0.1,localhost"
export no_proxy="${no_proxy:+$no_proxy,}127.0.0.1,localhost"
mkdir -p logs

stop_services() {
  for name in backend frontend; do
    if [ -f "logs/$name.pid" ]; then
      kill "$(cat "logs/$name.pid")" 2>/dev/null || true
      rm -f "logs/$name.pid"
    fi
  done
  pkill -f "uvicorn backend.main" 2>/dev/null || true
  pkill -f "frontend.*vite" 2>/dev/null || true
  echo "已停止"
}

if [ "${1:-}" = "stop" ]; then
  stop_services
  exit 0
fi

if [ ! -f "$ENV_FILE" ]; then
  echo "错误：找不到配置文件 ${ENV_FILE}（APP_ENV=${APP_ENV}）"
  echo "可用：$(ls -1 .env .env.remote .env.example 2>/dev/null | tr '\n' ' ')"
  echo "提示：APP_ENV=remote ./start.sh 会加载 .env.remote"
  exit 1
fi

if lsof -nP -tiTCP:8000 -sTCP:LISTEN >/dev/null 2>&1 || lsof -nP -tiTCP:5173 -sTCP:LISTEN >/dev/null 2>&1; then
  echo "错误：端口 8000 或 5173 已被占用。先运行 ./start.sh stop 再启动。"
  exit 1
fi

# 指向本地 Postgres 但数据库没跑时给出提示（不自动启动，避免副作用）
if grep -qE '^DATABASE_URL=.*(127\.0\.0\.1|localhost):5432' "$ENV_FILE" 2>/dev/null \
  && ! lsof -nP -tiTCP:5432 -sTCP:LISTEN >/dev/null 2>&1; then
  echo "[warn] $ENV_FILE 指向本地 Postgres，但 5432 未监听。请先执行：docker start rag-postgres"
  echo "[warn] 否则后端会降级为内存库，重启后数据丢失。"
fi

# 远程配置通常指向 Neon，本地连不上会降级内存库，提前提示
if grep -qE '^DATABASE_URL=.*(neon\.tech|user:password@)' "$ENV_FILE" 2>/dev/null; then
  echo "[warn] $ENV_FILE 的 DATABASE_URL 指向远程/占位符；本地调试建议用 .env（本地 Docker 库）。"
fi

PYTHON_BIN="${PYTHON_BIN:-python3}"
PIP_INDEX_URL="${PIP_INDEX_URL:-https://pypi.tuna.tsinghua.edu.cn/simple}"

if [ -d .venv ] && [ ! -x .venv/bin/python ]; then
  echo "[init] 检测到失效的 .venv，已备份后重建..."
  mv .venv ".venv.broken-$(date +%Y%m%d%H%M%S)"
fi
if [ ! -d .venv ]; then
  echo "[init] 创建虚拟环境..."
  "$PYTHON_BIN" -m venv .venv
fi
if ! .venv/bin/python -c "import fastapi, sqlalchemy, pgvector, psycopg" 2>/dev/null; then
  echo "[init] 安装 Python 依赖..."
  PIP_INDEX_URL="$PIP_INDEX_URL" .venv/bin/python -m pip install -r requirements.txt
fi
if [ ! -d frontend/node_modules ]; then
  echo "[init] 安装前端依赖..."
  (cd frontend && npm install)
fi

echo "[profile ] APP_ENV=$APP_ENV -> $ENV_FILE"
echo "[backend ] http://localhost:8000  (API 文档: http://localhost:8000/docs)"
echo "[frontend] http://localhost:5173"
echo "未配置 DATABASE_URL 时使用内存库，重启后数据丢失。"
echo "日志：logs/backend.log / logs/frontend.log，Ctrl+C 停止"

.venv/bin/python -m uvicorn backend.main:app --host 0.0.0.0 --port 8000 >logs/backend.log 2>&1 &
BACKEND_PID=$!
echo "$BACKEND_PID" > logs/backend.pid
(cd frontend && npm run dev >../logs/frontend.log 2>&1) &
FRONTEND_PID=$!
echo "$FRONTEND_PID" > logs/frontend.pid

trap stop_services INT TERM
while kill -0 "$BACKEND_PID" 2>/dev/null && kill -0 "$FRONTEND_PID" 2>/dev/null; do
  sleep 2
done
echo "检测到服务异常退出，最近日志："
tail -5 logs/backend.log || true
tail -5 logs/frontend.log || true
stop_services
