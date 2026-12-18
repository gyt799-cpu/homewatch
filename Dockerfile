# 第一阶段：构建 Vue 3 前端（使用宿主机原生架构构建静态产物，避免 ARM64 QEMU 模拟编译耗时）
FROM --platform=$BUILDPLATFORM node:22-alpine AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund || npm install --no-audit --no-fund
COPY frontend/ ./
ENV HW_OUT_DIR=/web/dist
RUN npm run build

# 第二阶段：Python 运行时 + 内置 WireGuard 远程安全隧道 + 内置 HTTPS 语音对讲
FROM python:3.12-slim-bookworm
WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HW_DATA_DIR=/data \
    HW_STATIC_DIR=/app/static \
    HW_PORT=8099 \
    HW_HTTPS_PORT=8443 \
    HW_WG_PORT=51820 \
    TZ=Asia/Shanghai

# 安装内置 WireGuard 所需轻量工具（wireguard-tools / iproute2 / iptables）
RUN apt-get update \
    && apt-get install -y --no-install-recommends wireguard-tools iproute2 iptables \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/app ./app
COPY --from=web /web/dist ./static

VOLUME ["/data"]
EXPOSE 8099/tcp 8443/tcp 51820/udp

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD sh -c 'python -c "import os, urllib.request; urllib.request.urlopen(f\"http://127.0.0.1:{os.getenv(\x27HW_PORT\x27, \x278099\x27)}/api/health\", timeout=3)"' || exit 1

CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${HW_PORT:-8099} --proxy-headers"]
