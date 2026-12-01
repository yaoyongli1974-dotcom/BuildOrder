# 筑序前端镜像：Node 构建静态资源 + nginx 托管并提供 /api 反向代理
# 从仓库根目录构建：docker build -f deployment/frontend/Dockerfile -t zhuxu-frontend .
FROM node:20-alpine AS build

WORKDIR /app
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM nginxinc/nginx-unprivileged:1.27-alpine

COPY --from=build --chown=101:101 /app/dist/ /usr/share/nginx/html/
RUN ls -la /usr/share/nginx/html && test -f /usr/share/nginx/html/index.html
COPY deployment/nginx/nginx.conf /etc/nginx/conf.d/default.conf

EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD wget -q -O - http://127.0.0.1:8080/healthz || exit 1

CMD ["nginx", "-g", "daemon off;"]
