# 前端 RAG Demo（React + Vite）部署镜像
# 构建上下文为 frontend/ 目录：把 frontend/ 上传到服务器后在该目录执行
#   docker build -t rag-frontend .
# 运行（前后端在同一自定义网络时）：
#   docker network create rag-net
#   docker run -d --name rag-frontend --network rag-net -p 80:80 \
#     -e API_UPSTREAM=http://rag-backend:8000 \
#     rag-frontend
# 说明：API_UPSTREAM 指向后端地址（不要带结尾斜杠）。容器内 127.0.0.1 指向容器自身，
#       后端若在宿主机直接运行，请用 host.docker.internal 并加 --add-host=host.docker.internal:host-gateway。
#       PORT 由平台注入时自动生效，默认 80。

FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM nginx:1.27-alpine
ENV PORT=80 \
    API_UPSTREAM=http://rag-backend:8000

# envsubst 用于在容器启动时把 PORT / API_UPSTREAM 写进 nginx 配置
RUN apk add --no-cache gettext

COPY --from=build /app/dist /usr/share/nginx/html
COPY nginx.conf.template /etc/nginx/rag-template/default.conf.template

# 借助 nginx 官方镜像的 /docker-entrypoint.d 机制，启动前渲染配置
RUN cat > /docker-entrypoint.d/40-envsubst.sh <<'EOF'
#!/bin/sh
set -e
envsubst '${API_UPSTREAM} ${PORT}' \
  < /etc/nginx/rag-template/default.conf.template \
  > /etc/nginx/conf.d/default.conf
EOF
RUN chmod +x /docker-entrypoint.d/40-envsubst.sh

EXPOSE 80

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD wget -q -O - "http://127.0.0.1:${PORT}/healthz" || exit 1
