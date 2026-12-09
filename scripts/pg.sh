#!/usr/bin/env bash
# Docker 里的 PostgreSQL 容器管理。
set -euo pipefail

CONTAINER="${CONTAINER:-rag-postgres}"
DB_NAME="${DB_NAME:-minirag}"
DB_USER="${DB_USER:-rag}"
DB_PASS="${DB_PASS:-ragpass}"

usage() {
  cat <<EOF
用法: scripts/pg.sh <命令>

  start    启动容器（不存在则按 pgvector/pgvector:pg16 创建）
  stop     停止容器
  status   容器状态 + 连接检查
  psql     用 rag 账号进入 $DB_NAME 库
  log      跟踪容器日志

环境变量: CONTAINER(默认 rag-postgres) DB_NAME(默认 minirag)
EOF
}

running() {
  [ "$(docker inspect -f '{{.State.Running}}' "$CONTAINER" 2>/dev/null)" = "true" ]
}

case "${1:-}" in
  start)
    if docker inspect "$CONTAINER" >/dev/null 2>&1; then
      running || docker start "$CONTAINER" >/dev/null
    else
      docker run -d --name "$CONTAINER" \
        -e POSTGRES_USER="$DB_USER" \
        -e POSTGRES_PASSWORD="$DB_PASS" \
        -e POSTGRES_DB="$DB_NAME" \
        -p 5432:5432 \
        -v rag-postgres-data:/var/lib/postgresql/data \
        pgvector/pgvector:pg16 >/dev/null
    fi
    printf '等待数据库就绪'
    for _ in $(seq 1 30); do
      if docker exec "$CONTAINER" pg_isready -U "$DB_USER" >/dev/null 2>&1; then
        echo " ok"
        exit 0
      fi
      printf '.'
      sleep 1
    done
    echo
    echo "启动超时，查看日志: docker logs $CONTAINER" >&2
    exit 1
    ;;
  stop)
    if running; then
      docker stop "$CONTAINER" >/dev/null
      echo "已停止 $CONTAINER"
    else
      echo "$CONTAINER 未运行"
    fi
    ;;
  status)
    docker ps -a --filter "name=^${CONTAINER}$" \
      --format 'table {{.Names}}\t{{.Image}}\t{{.Status}}\t{{.Ports}}'
    if running; then
      docker exec "$CONTAINER" pg_isready -U "$DB_USER" || true
      docker exec "$CONTAINER" psql -U "$DB_USER" -d "$DB_NAME" -tAc \
        "SELECT 'pgvector '||extversion FROM pg_extension WHERE extname='vector';" 2>/dev/null || true
    fi
    ;;
  psql)
    docker exec -it "$CONTAINER" psql -U "$DB_USER" -d "$DB_NAME"
    ;;
  log)
    docker logs -f "$CONTAINER"
    ;;
  *)
    usage
    exit 1
    ;;
esac
