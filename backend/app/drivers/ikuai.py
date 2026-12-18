"""爱快（iKuai）软路由驱动。

支持两种认证方式：
1. 爱快 4.0 个人 API 令牌（推荐）：用户名留空，密码栏直接粘贴个人 API 令牌（走 /api/v4.0/monitoring/*）
2. 爱快 3.x / 4.x Web 后台账号密码：填写用户名与密码（走 /Action/login + /Action/call）
"""
from __future__ import annotations

import base64
import hashlib
from typing import Any

import httpx

from .base import Driver, DriverError, to_float


class IkuaiDriver(Driver):
    type = "ikuai"
    label = "爱快软路由"
    icon = "router"
    description = "爱快路由：CPU/内存/温度、实时网速、WAN 状态、在线终端"
    url_placeholder = "https://192.168.1.1 或 http://192.168.1.1"
    username_label = "用户名（使用 API 令牌时留空）"
    username_required = False
    password_label = "个人 API 令牌 / 密码"
    password_required = True
    help = "爱快 4.0 推荐用户名留空，在爱快「个人API令牌」新建令牌并粘贴到密码栏（地址用 https://）；3.x 或账号模式请填写管理员账号密码。"
    option_fields = [
        {"key": "client_limit", "label": "在线终端最多显示条数", "type": "number", "default": 200},
    ]
    metrics = {
        "online": {"label": "在线", "unit": ""},
        "cpu": {"label": "CPU", "unit": "%"},
        "mem": {"label": "内存", "unit": "%"},
        "temp_cpu": {"label": "CPU 温度", "unit": "°C"},
        "net_rx": {"label": "下行速率", "unit": "B/s"},
        "net_tx": {"label": "上行速率", "unit": "B/s"},
        "conn": {"label": "连接数", "unit": ""},
        "online_users": {"label": "在线终端", "unit": "台"},
        "wan_down": {"label": "WAN 断线数", "unit": "条"},
    }

    _logged_in = False

    def __init__(self, device: dict[str, Any]):
        super().__init__(device)
        # 令牌模式默认走 https（爱快 4.0 默认 HTTPS）
        raw_url = device["url"].strip().rstrip("/")
        if not self.username and not raw_url.startswith(("http://", "https://")):
            self.url = "https://" + raw_url

    # ====================== 4.0 API 令牌模式 ======================
    async def _v4_get(self, path: str, params: dict | None = None) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self.password.strip()}"}
        try:
            r = await self.client.get(path, headers=headers, params=params)
        except httpx.HTTPError as e:
            raise DriverError(f"无法连接爱快 API: {e or type(e).__name__}") from e
        if r.status_code == 401:
            raise DriverError("爱快 API 令牌无效或已过期，请检查个人 API 令牌")
        try:
            res = r.json()
        except ValueError as e:
            raise DriverError(f"爱快返回非 JSON（HTTP {r.status_code}），请确认地址为 https:// 且固件为 4.0+") from e
        if res.get("code") not in (0, None):
            raise DriverError(f"爱快 API 错误：{res.get('message') or res}")
        return res.get("results") or {}

    async def _collect_v4_token(self) -> dict[str, Any]:
        sys_res = await self._v4_get("/api/v4.0/monitoring/system")
        sysstat = sys_res.get("sysinfo") or sys_res
        iface_res: dict[str, Any] = {}
        try:
            iface_res = await self._v4_get("/api/v4.0/monitoring/interfaces-status")
        except DriverError:
            pass
        limit = int(self.options.get("client_limit") or 200)
        lan_res: dict[str, Any] = {}
        try:
            lan_res = await self._v4_get("/api/v4.0/monitoring/clients-online", {"page": 1, "page_size": limit})
        except DriverError:
            pass
        return self._format(sysstat, iface_res, lan_res)

    # ====================== Web 账号密码模式（3.x / 4.x 兼容） ======================
    async def _login(self) -> None:
        pwd = self.password
        body = {
            "username": self.username,
            "passwd": hashlib.md5(pwd.encode()).hexdigest(),
            "pass": base64.b64encode(("salt_11" + pwd).encode()).decode(),
            "remember_password": "",
        }
        try:
            r = await self.client.post("/Action/login", json=body)
            res = r.json()
        except (httpx.HTTPError, ValueError) as e:
            raise DriverError(f"无法连接爱快: {e or type(e).__name__}") from e
        ok = (
            res.get("Result") in (10000, 0)
            or res.get("code") == 0
            or str(res.get("ErrMsg", "")).lower() == "success"
            or str(res.get("message", "")).lower() == "success"
        )
        if not ok:
            raise DriverError(f"爱快登录失败：{res.get('ErrMsg') or res.get('message') or res}")
        self._logged_in = True

    async def call(self, func_name: str, action: str = "show", param: dict | None = None) -> Any:
        if not self._logged_in:
            await self._login()
        payload = {"func_name": func_name, "action": action, "param": param or {}}
        for attempt in range(2):
            try:
                r = await self.client.post("/Action/call", json=payload)
                res = r.json()
            except (httpx.HTTPError, ValueError) as e:
                raise DriverError(f"爱快接口请求失败: {e or type(e).__name__}") from e
            # 爱快 4.x 响应格式：{code: 0, message: "Success", results: {...}}
            if "code" in res:
                if res["code"] in (10014, 10013, 3007) and attempt == 0:
                    await self._login()
                    continue
                if res["code"] != 0:
                    raise DriverError(f"爱快接口 {func_name} 返回错误：{res.get('message')}")
                return res.get("results") or {}
            # 爱快 3.x 响应格式：{Result: 30000, ErrMsg: "Success", Data: {...}}
            code = res.get("Result")
            need_login = code in (10014, 10013) or (
                code != 30000 and "login" in str(res.get("ErrMsg", "")).lower())
            if need_login:
                if attempt == 0:
                    await self._login()
                    continue
                raise DriverError("爱快会话失效，登录后仍无法访问")
            if code not in (30000, 10000, 0):
                raise DriverError(f"爱快接口 {func_name} 返回错误：{res.get('ErrMsg')}")
            return res.get("Data") or {}
        return {}

    async def _collect_web(self) -> dict[str, Any]:
        home = await self.call("homepage", "show", {"TYPE": "sysstat,ac_status"})
        sysstat = dict(home.get("sysstat") or {})
        # 爱快 4.x 的 homepage 不含 cpu/memory/stream，需补调 sysstat
        if "cpu" not in sysstat:
            try:
                extra = await self.call("sysstat", "show", {"TYPE": "verinfo,cpu,memory,stream,cputemp,online_user"})
                if isinstance(extra, dict):
                    sysstat.update(extra)
            except DriverError:
                pass
        iface: dict[str, Any] = {}
        try:
            iface = await self.call("monitor_iface", "show", {"TYPE": "iface_check,iface_stream"})
        except DriverError:
            pass
        limit = int(self.options.get("client_limit") or 200)
        lan: dict[str, Any] = {}
        try:
            lan = await self.call("monitor_lanip", "show", {
                "TYPE": "data,total", "ORDER_BY": "download", "ORDER": "desc", "limit": f"0,{limit}"})
        except DriverError:
            pass
        return self._format(sysstat, iface, lan)

    # ====================== 统一采集与数据整理 ======================
    async def collect(self) -> dict[str, Any]:
        if not self.username:
            return await self._collect_v4_token()
        return await self._collect_web()

    def _format(self, sysstat: dict, iface: dict, lan: dict) -> dict[str, Any]:
        cpu_list = sysstat.get("cpu") or []
        cpu = to_float(cpu_list[0] if cpu_list else None, 0)
        temps = [to_float(t) for t in (sysstat.get("cputemp") or []) if to_float(t) is not None]
        mem = sysstat.get("memory") or {}
        stream = sysstat.get("stream") or {}
        online = sysstat.get("online_user") or {}
        ver = sysstat.get("verinfo") or {}

        mem_pct = to_float(mem.get("used"))
        total_kb = to_float(mem.get("total"), 0) or 0
        if mem_pct is None and total_kb:
            avail = to_float(mem.get("available"), 0) or 0
            mem_pct = round((1 - avail / total_kb) * 100, 1)

        wans = []
        streams = {s.get("interface"): s for s in iface.get("iface_stream") or []}
        for c in iface.get("iface_check") or []:
            name = c.get("interface")
            s = streams.get(name, {})
            wans.append({
                "interface": name,
                "comment": s.get("comment") or c.get("comment") or "",
                "ip_addr": c.get("ip_addr"),
                "gateway": c.get("gateway"),
                "internet": c.get("internet"),
                "ok": c.get("result") == "success",
                "errmsg": c.get("errmsg"),
                "upload": to_float(s.get("upload"), 0),
                "download": to_float(s.get("download"), 0),
                "total_up": to_float(s.get("total_up"), 0),
                "total_down": to_float(s.get("total_down"), 0),
                "connect_num": to_float(s.get("connect_num"), 0),
            })

        clients = []
        for c in lan.get("data") or []:
            clients.append({
                "ip": c.get("ip_addr"),
                "mac": c.get("mac"),
                "name": c.get("comment") or c.get("hostname") or c.get("client_model") or c.get("client_device") or "",
                "upload": to_float(c.get("upload"), 0),
                "download": to_float(c.get("download"), 0),
                "total_up": to_float(c.get("total_up"), 0),
                "total_down": to_float(c.get("total_down"), 0),
                "connect_num": to_float(c.get("connect_num"), 0),
                "link": c.get("link_type") or c.get("frequencies") or c.get("ssid") or c.get("interface") or "",
            })

        metrics: dict[str, Any] = {
            "cpu": cpu,
            "mem": mem_pct,
            "net_rx": to_float(stream.get("download"), 0),
            "net_tx": to_float(stream.get("upload"), 0),
            "conn": to_float(stream.get("connect_num"), 0),
            "online_users": to_float(online.get("count"), len(clients)),
            "wan_down": sum(1 for w in wans if not w["ok"]),
        }
        if temps:
            metrics["temp_cpu"] = max(temps)

        return {
            "metrics": metrics,
            "data": {
                "hostname": sysstat.get("hostname"),
                "version": ver.get("verstring") or ver.get("version"),
                "model": ver.get("modelname"),
                "uptime": to_float(sysstat.get("uptime")),
                "cpu_cores": [to_float(x, 0) for x in cpu_list[1:]],
                "mem_total_kb": total_kb,
                "total_up": to_float(stream.get("total_up"), 0),
                "total_down": to_float(stream.get("total_down"), 0),
                "online_wired": online.get("count_wired"),
                "online_wireless": online.get("count_wireless"),
                "wans": wans,
                "clients": clients,
            },
        }
