#!/usr/bin/env bash
# 把 .env.remote 里的变量同步到 Vercel 项目环境变量。
#
#   ./scripts/vercel-env.sh --dry-run        # 只打印，不调用 CLI
#   ./scripts/vercel-env.sh                  # 推送到 production + preview
#   ./scripts/vercel-env.sh --env production # 只推 production
#   ./scripts/vercel-env.sh -f .env.staging  # 指定其他文件
#
# 依赖：Vercel CLI（npm i -g vercel）且当前目录已 vercel link。
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${ENV_FILE:-$ROOT_DIR/.env.remote}"
TARGET_ENVS="production,preview"
DRY_RUN=0

usage() {
  cat <<'EOF'
用法: scripts/vercel-env.sh [选项]

  -f, --file <path>   环境变量文件，默认 .env.remote
  -e, --env <list>    目标环境，逗号分隔，默认 production,preview
      --dry-run       只打印将要推送的键值，不调用 Vercel CLI
  -h, --help          显示帮助
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    -f|--file) ENV_FILE="${2:-}"; shift 2 ;;
    -e|--env) TARGET_ENVS="${2:-}"; shift 2 ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "未知参数: $1" >&2; usage; exit 1 ;;
  esac
done

if [[ ! -f "$ENV_FILE" ]]; then
  echo "错误：找不到 $ENV_FILE" >&2
  exit 1
fi

if [[ "$DRY_RUN" -eq 0 ]]; then
  if ! command -v vercel >/dev/null 2>&1; then
    echo "错误：未安装 Vercel CLI。执行 npm i -g vercel 后重试。" >&2
    exit 1
  fi
  if [[ ! -f "$ROOT_DIR/.vercel/project.json" ]]; then
    echo "错误：当前目录未关联 Vercel 项目。先在项目根执行 vercel link。" >&2
    exit 1
  fi
fi

# 收集 KEY<TAB>VALUE，同时做基础校验
PAIRS="$(mktemp)"
trap 'rm -f "$PAIRS"' EXIT

while IFS= read -r line || [[ -n "$line" ]]; do
  line="${line%$'\r'}"
  [[ "$line" =~ ^[[:space:]]*# ]] && continue
  [[ "$line" =~ ^[[:space:]]*$ ]] && continue
  [[ "$line" == *=* ]] || continue

  key="${line%%=*}"
  value="${line#*=}"
  key="${key//[[:space:]]/}"
  value="${value#"${value%%[![:space:]]*}"}"
  value="${value%"${value##*[![:space:]]}"}"

  # 去掉成对的引号
  if [[ ${#value} -ge 2 ]]; then
    first="${value:0:1}"
    last="${value: -1}"
    if [[ "$first" == "$last" && ( "$first" == '"' || "$first" == "'" ) ]]; then
      value="${value:1:${#value}-2}"
    fi
  fi

  [[ "$key" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || {
    echo "跳过非法键名：$key" >&2
    continue
  }

  # 空值不推送（例如可选的 RERANK_*），否则会覆盖成空字符串
  [[ -z "$value" ]] && continue

  case "$key" in
    DATABASE_URL)
      case "$value" in
        *127.0.0.1*|*localhost*|*user:password@*|*ep-xxx*)
          if [[ "$DRY_RUN" -eq 1 ]]; then
            echo "警告：DATABASE_URL 仍是本地地址或占位符，真实推送会被拒绝。" >&2
          else
            echo "错误：DATABASE_URL 指向本地或仍是占位符，Vercel 容器访问不到。" >&2
            echo "      请换成 Neon 连接串后再同步：$value" >&2
            exit 1
          fi
          ;;
      esac
      ;;
  esac

  printf '%s\t%s\n' "$key" "$value" >> "$PAIRS"
done < "$ENV_FILE"

COUNT="$(wc -l < "$PAIRS" | tr -d ' ')"
if [[ "$COUNT" -eq 0 ]]; then
  echo "没有可推送的变量（全部为空或被注释）。" >&2
  exit 1
fi

echo "文件：$ENV_FILE"
echo "目标环境：$TARGET_ENVS"
echo "变量数量：$COUNT"
echo

while IFS=$'\t' read -r key value; do
  case "$key" in
    *KEY*|*TOKEN*|*SECRET*|*PASSWORD*) TYPE_ARGS=(--sensitive) ;;
    *) TYPE_ARGS=(--type config) ;;
  esac

  if [[ "$DRY_RUN" -eq 1 ]]; then
    printf '  %-28s = %s\n' "$key" "$value"
    continue
  fi

  printf '  %-28s ... ' "$key"
  if vercel env add "$key" --environment "$TARGET_ENVS" --value "$value" \
      --force --yes "${TYPE_ARGS[@]}" >/dev/null 2>&1; then
    echo "ok"
  else
    echo "失败"
    echo "  手动重试：vercel env add $key --environment $TARGET_ENVS --force" >&2
    exit 1
  fi
done < "$PAIRS"

echo
if [[ "$DRY_RUN" -eq 1 ]]; then
  echo "dry-run 完成，未调用 Vercel CLI。"
else
  echo "同步完成。改动环境变量后需要重新部署才生效：vercel --prod"
fi
