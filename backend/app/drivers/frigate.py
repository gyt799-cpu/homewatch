"""Frigate NVR 驱动。

- 端口 5000（未鉴权）：用户名密码留空即可
- 端口 8971（0.14+ 鉴权，HTTPS）：填写 Frigate 用户名密码
"""
from __future__ import annotations

import asyncio
import time
from typing import Any, AsyncIterator
from urllib.parse import quote, urlparse

import httpx

from .base import Driver, DriverError, to_float


class FrigateDriver(Driver):
    type = "frigate"
    label = "Frigate 监控"
    icon = "camera"
    description = "Frigate NVR：摄像头状态、实时画面、识别事件"
    url_placeholder = "http://192.168.1.20:5000 或 https://192.168.1.20:8971"
    help = "使用 5000 端口无需账号；使用 8971 端口请填写 Frigate 登录账号密码。"
    option_fields = [
        {"key": "event_limit", "label": "展示最近事件数", "type": "number", "default": 30},
    ]
    metrics = {
        "online": {"label": "在线", "unit": ""},
        "cameras_total": {"label": "摄像头总数", "unit": "个"},
        "cameras_online": {"label": "在线摄像头", "unit": "个"},
        "detection_fps": {"label": "检测帧率", "unit": "fps"},
        "inference_ms": {"label": "推理耗时", "unit": "ms"},
        "storage_pct": {"label": "录像存储占用", "unit": "%"},
        "events_1h": {"label": "近1小时事件", "unit": "个"},
    }

    def __init__(self, device: dict[str, Any]):
        super().__init__(device)
        self._logged_in = False
        self._login_lock = asyncio.Lock()
        self._stream_map: dict[str, list[str]] = {}
        self._config_ts = 0.0

    async def _login(self, force: bool = False) -> None:
        if not self.username:
            return
        async with self._login_lock:
            if self._logged_in and not force:
                return
            r = await self.client.post("/api/login", json={"user": self.username, "password": self.password})
            if r.status_code >= 400:
                raise DriverError(f"Frigate 登录失败（HTTP {r.status_code}）")
            self._logged_in = True

    async def _get(self, path: str, **kw) -> httpx.Response:
        if self.username and not self._logged_in:
            await self._login()
        r = await self.client.get(path, **kw)
        if r.status_code == 401 and self.username:
            await self._login(force=True)
            r = await self.client.get(path, **kw)
        if r.status_code == 401:
            raise DriverError("Frigate 需要登录，请填写用户名和密码")
        return r

    async def collect(self) -> dict[str, Any]:
        try:
            r = await self._get("/api/stats")
            r.raise_for_status()
            stats = r.json()
        except httpx.HTTPError as e:
            raise DriverError(f"无法连接 Frigate: {e or type(e).__name__}") from e

        # 读取一次 Frigate 配置（缓存 5 分钟），识别每个摄像头对应的 go2rtc 流名称
        if time.time() - self._config_ts > 300:
            try:
                cr = await self._get("/api/config")
                if cr.status_code == 200:
                    cfg = cr.json() or {}
                    smap: dict[str, list[str]] = {}
                    for cname, ccfg in (cfg.get("cameras") or {}).items():
                        live = (ccfg or {}).get("live") or {}
                        streams_obj = live.get("streams")
                        names: list[str] = []
                        if isinstance(streams_obj, dict):
                            names = [str(v) for v in streams_obj.values() if v]
                        elif isinstance(streams_obj, list):
                            names = [str(v) for v in streams_obj if v]
                        if not names and live.get("stream_name"):
                            names = [str(live["stream_name"])]
                        if names:
                            smap[cname] = names
                    self._stream_map = smap
                    self._config_ts = time.time()
            except Exception:  # noqa: BLE001
                pass

        cameras = []
        for name, c in (stats.get("cameras") or {}).items():
            fps = to_float(c.get("camera_fps"), 0)
            s_list = self._stream_map.get(name) or [name]
            cameras.append({
                "name": name,
                "stream": s_list[0],
                "streams": s_list,
                "camera_fps": fps,
                "process_fps": to_float(c.get("process_fps"), 0),
                "detection_fps": to_float(c.get("detection_fps"), 0),
                "skipped_fps": to_float(c.get("skipped_fps"), 0),
                "online": fps > 0,
            })

        detectors = []
        for name, d in (stats.get("detectors") or {}).items():
            detectors.append({"name": name, "inference_speed": to_float(d.get("inference_speed"), 0)})

        service = stats.get("service") or {}
        storage = []
        rec_pct = None
        for path, s in (service.get("storage") or {}).items():
            total = to_float(s.get("total"), 0) or 0
            used = to_float(s.get("used"), 0) or 0
            pct = round(used / total * 100, 1) if total else 0
            storage.append({"path": path, "total_mb": total, "used_mb": used, "pct": pct})
            if "recordings" in path:
                rec_pct = pct

        # 最近事件
        limit = int(self.options.get("event_limit") or 60)
        events: list[dict[str, Any]] = []
        events_1h = 0
        try:
            er = await self._get("/api/events", params={"limit": limit})
            if er.status_code == 200:
                hour_ago = time.time() - 3600
                for e in er.json():
                    score = e.get("top_score") or (e.get("data") or {}).get("top_score") \
                        or (e.get("data") or {}).get("score")
                    events.append({
                        "id": e.get("id"),
                        "camera": e.get("camera"),
                        "label": e.get("label"),
                        "sub_label": e.get("sub_label"),
                        "zones": e.get("zones") or [],
                        "start_time": e.get("start_time"),
                        "end_time": e.get("end_time"),
                        "score": score,
                        "has_snapshot": e.get("has_snapshot"),
                        "has_clip": e.get("has_clip"),
                    })
                    if (e.get("start_time") or 0) >= hour_ago:
                        events_1h += 1
        except httpx.HTTPError:
            pass

        infer = [d["inference_speed"] for d in detectors if d["inference_speed"]]
        metrics = {
            "cameras_total": len(cameras),
            "cameras_online": sum(1 for c in cameras if c["online"]),
            "detection_fps": to_float(stats.get("detection_fps"), 0),
            "inference_ms": round(sum(infer) / len(infer), 2) if infer else 0,
            "events_1h": events_1h,
        }
        if rec_pct is not None:
            metrics["storage_pct"] = rec_pct

        return {
            "metrics": metrics,
            "data": {
                "version": service.get("version"),
                "latest_version": service.get("latest_version"),
                "uptime": service.get("uptime"),
                "cameras": cameras,
                "detectors": detectors,
                "storage": storage,
                "events": events,
            },
        }

    async def fetch_json(self, path: str, params: dict | None = None) -> Any:
        try:
            r = await self._get(path, params=params)
        except httpx.HTTPError as e:
            raise DriverError(f"请求 Frigate 失败: {e or type(e).__name__}") from e
        if r.status_code != 200:
            raise DriverError(f"Frigate 接口返回 HTTP {r.status_code}")
        return r.json()

    async def stream_media(
        self, path: str, params: dict | None = None, range_header: str | None = None,
        cache_control: str = "no-store",
    ) -> tuple[AsyncIterator[bytes], int, dict[str, str]]:
        """代理 MP4 录像流，完整透传 HTTP Range 头部以支持进度条拖动。"""
        if self.username and not self._logged_in:
            await self._login()
        headers = {"Range": range_header} if range_header else {}
        client = httpx.AsyncClient(
            base_url=self.url, verify=False, timeout=httpx.Timeout(20, read=None),
            cookies=self.client.cookies,
        )
        req = client.build_request("GET", path, params=params, headers=headers)
        resp = await client.send(req, stream=True)
        if resp.status_code == 401 and self.username:
            await resp.aclose()
            await self._login(force=True)
            client.cookies.update(self.client.cookies)
            req = client.build_request("GET", path, params=params, headers=headers)
            resp = await client.send(req, stream=True)
        if resp.status_code not in (200, 206):
            code = resp.status_code
            await resp.aclose()
            await client.aclose()
            raise DriverError(f"获取录像流失败 HTTP {code}")

        out_headers: dict[str, str] = {"Cache-Control": cache_control}
        for k in ("content-type", "content-length", "content-range", "accept-ranges"):
            if k in resp.headers:
                out_headers[k.title()] = resp.headers[k]
        out_headers.setdefault("Content-Type", "video/mp4")
        out_headers.setdefault("Accept-Ranges", "bytes")
        status = resp.status_code

        async def gen():
            try:
                async for chunk in resp.aiter_bytes(chunk_size=65536):
                    yield chunk
            finally:
                await resp.aclose()
                await client.aclose()

        return gen(), status, out_headers

    # ---------- 图片 / 视频代理 ----------
    async def fetch_image(self, path: str, params: dict | None = None) -> tuple[bytes, str]:
        r = await self._get(path, params=params)
        if r.status_code != 200:
            raise DriverError(f"获取图片失败 HTTP {r.status_code}")
        return r.content, r.headers.get("content-type", "image/jpeg")

    async def stream(self, path: str, params: dict | None = None) -> tuple[AsyncIterator[bytes], str]:
        """代理 MJPEG 流。返回 (迭代器, content-type)。"""
        if self.username and not self._logged_in:
            await self._login()
        client = httpx.AsyncClient(base_url=self.url, verify=False, timeout=httpx.Timeout(10, read=None),
                                   cookies=self.client.cookies)
        req = client.build_request("GET", path, params=params)
        resp = await client.send(req, stream=True)
        if resp.status_code != 200:
            await resp.aclose()
            await client.aclose()
            raise DriverError(f"打开视频流失败 HTTP {resp.status_code}")
        ctype = resp.headers.get("content-type", "multipart/x-mixed-replace;boundary=frame")

        async def gen():
            try:
                async for chunk in resp.aiter_raw():
                    yield chunk
            finally:
                await resp.aclose()
                await client.aclose()

        return gen(), ctype

    # ---------- WebRTC / go2rtc 双向语音对讲 ----------
    async def ensure_auth(self, force: bool = False) -> None:
        if self.username and (force or not self._logged_in):
            await self._login(force=force)

    def webrtc_ws_candidates(self, stream: str) -> list[tuple[str, dict[str, str]]]:
        """返回上游 go2rtc WebSocket 候选地址列表（兼容 8971 HTTPS / 5000 HTTP / 1984 直连）。"""
        p = urlparse(self.url)
        ws_scheme = "wss" if p.scheme == "https" else "ws"
        origin = f"{p.scheme}://{p.netloc}"
        cookie_str = "; ".join(f"{k}={v}" for k, v in self.client.cookies.items())
        headers: dict[str, str] = {"Origin": origin}
        if cookie_str:
            headers["Cookie"] = cookie_str
        q = quote(stream, safe="")
        cands = [
            (f"{ws_scheme}://{p.netloc}/live/webrtc/api/ws?src={q}", headers),
            (f"{ws_scheme}://{p.netloc}/api/go2rtc/ws?src={q}", headers),
        ]
        if p.hostname:
            cands.append((f"ws://{p.hostname}:1984/api/ws?src={q}", {"Origin": f"http://{p.hostname}:1984"}))
        return cands

    async def webrtc_offer_http(self, stream: str, sdp: str) -> str:
        """HTTP POST SDP 交换兜底（适用于仅暴露 5000 端口的 Frigate）。"""
        await self.ensure_auth()
        r = await self.client.post(
            "/api/go2rtc/webrtc",
            params={"src": stream},
            content=sdp.encode("utf-8"),
            headers={"Content-Type": "application/sdp"},
        )
        if r.status_code == 401 and self.username:
            await self.ensure_auth(force=True)
            r = await self.client.post(
                "/api/go2rtc/webrtc",
                params={"src": stream},
                content=sdp.encode("utf-8"),
                headers={"Content-Type": "application/sdp"},
            )
        if r.status_code >= 400:
            raise DriverError(f"Frigate WebRTC 协商失败 HTTP {r.status_code}")
        text = r.text
        if text.lstrip().startswith("{"):
            try:
                j = r.json()
                return j.get("value") or j.get("sdp") or text
            except Exception:  # noqa: BLE001
                pass
        return text
