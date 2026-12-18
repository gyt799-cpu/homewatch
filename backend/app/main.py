"""HomeWatch 入口。"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import config, wireguard
from .api import router
from .config import DATA_DIR, HTTPS_PORT, STATIC_DIR
from .db import init_db
from .monitor import monitor
from .tls import ensure_self_signed_cert, pick_free_port

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("asyncssh").setLevel(logging.WARNING)
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger(__name__)

VERSION = "0.1.0"


@asynccontextmanager
async def lifespan(app_inst: FastAPI):
    init_db()
    await monitor.start()
    https_server: uvicorn.Server | None = None
    https_task: asyncio.Task | None = None
    if HTTPS_PORT > 0:
        port = pick_free_port(HTTPS_PORT)
        if port:
            try:
                cert, key = ensure_self_signed_cert(DATA_DIR / "ssl")
                cfg = uvicorn.Config(
                    app_inst,
                    host="0.0.0.0",
                    port=port,
                    ssl_certfile=str(cert),
                    ssl_keyfile=str(key),
                    lifespan="off",
                    proxy_headers=True,
                    log_level="warning",
                )
                https_server = uvicorn.Server(cfg)
                https_server.install_signal_handlers = lambda: None
                https_task = asyncio.create_task(https_server.serve())
                config.ACTIVE_HTTPS_PORT = port
                log.info("已同时启动 HTTPS 服务（端口 %s），用于 WebRTC 实时语音对讲", port)
            except Exception as e:  # noqa: BLE001
                log.warning("启动内置 HTTPS 服务失败（不影响 HTTP 使用）: %s", e)
    wireguard.startup()
    try:
        yield
    finally:
        if https_server:
            https_server.should_exit = True
        if https_task:
            try:
                await asyncio.wait_for(https_task, timeout=3)
            except Exception:  # noqa: BLE001
                https_task.cancel()
        await monitor.stop()


app = FastAPI(title="HomeWatch", version=VERSION, lifespan=lifespan, docs_url="/api/docs", redoc_url=None,
              openapi_url="/api/openapi.json")
app.include_router(router)


@app.get("/api/health")
def health():
    return {"ok": True, "version": VERSION, "https_port": config.ACTIVE_HTTPS_PORT}


# ---------- 前端静态资源（SPA） ----------
if (STATIC_DIR / "assets").exists():
    app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str):
    if path.startswith("api/"):
        raise HTTPException(404)
    f = STATIC_DIR / path
    if path and f.is_file() and STATIC_DIR in f.resolve().parents:
        return FileResponse(f)
    index = STATIC_DIR / "index.html"
    if index.exists():
        return FileResponse(index)
    return JSONResponse({"msg": "前端未构建，请先在 frontend 目录执行 npm run build"}, status_code=404)
