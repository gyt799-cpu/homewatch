# 第一阶段：构建 Vue 3 前端
FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund || npm install --no-audit --no-fund
COPY frontend/ ./
ENV HW_OUT_DIR=/web/dist
RUN npm run build

# 第二阶段：Python 运行时（单容器托管前后端 + 内置 HTTPS 语音对讲服务）
FROM python:3.12-slim-bookworm
WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HW_DATA_DIR=/data \
    HW_STATIC_DIR=/app/static \
    HW_PORT=8099 \
    TZ=Asia/Shanghai

COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/app ./app
COPY --from=web /web/dist ./static

VOLUME ["/data"]
EXPOSE 8099 8443

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD sh -c 'python -c "import os, urllib.request; urllib.request.urlopen(f\"http://127.0.0.1:{os.getenv(\x27HW_PORT\x27, \x278099\x27)}/api/health\", timeout=3)"' || exit 1

CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${HW_PORT:-8099} --proxy-headers"]
