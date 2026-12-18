"""Home Assistant 驱动。

认证两种方式：
1. 用户名留空，密码处填写「长期访问令牌」（推荐，HA 个人资料 -> 安全 -> 长期访问令牌）
2. 填写 HA 登录用户名 + 密码（自动走 login_flow 获取令牌，不支持开启了 MFA 的账号）
"""
from __future__ import annotations

import time
from typing import Any

import httpx

from .base import Driver, DriverError

DEFAULT_DOMAINS = ("light,switch,fan,cover,climate,sensor,binary_sensor,input_boolean,scene,script,"
                   "automation,lock,media_player,button,person,vacuum,water_heater,humidifier,weather")
KEEP_ATTRS = ("brightness", "color_temp", "color_temp_kelvin", "min_color_temp_kelvin", "max_color_temp_kelvin",
              "supported_color_modes", "color_mode", "effect_list", "effect",
              "current_temperature", "temperature", "humidity", "hvac_modes",
              "hvac_action", "current_position", "percentage", "media_title", "volume_level",
              "is_volume_muted", "supported_features",
              "battery_level", "min_temp", "max_temp", "target_temp_step", "operation_mode", "operation_list")


class HomeAssistantDriver(Driver):
    type = "homeassistant"
    label = "Home Assistant"
    icon = "home"
    description = "智能家居：实体状态查看与设备控制"
    url_placeholder = "http://192.168.1.30:8123"
    username_label = "用户名（使用令牌时留空）"
    password_label = "密码 / 长期访问令牌"
    password_required = True
    help = "推荐用户名留空、密码处粘贴长期访问令牌；也可直接填写 HA 账号密码（不支持两步验证）。"
    option_fields = [
        {"key": "domains", "label": "显示的实体类型（逗号分隔）", "type": "text", "default": DEFAULT_DOMAINS},
        {"key": "pinned", "label": "首页置顶实体（逗号分隔 entity_id，可在详情页点星标）", "type": "text",
         "default": ""},
    ]
    metrics = {
        "online": {"label": "在线", "unit": ""},
        "entities": {"label": "实体数", "unit": "个"},
        "unavailable": {"label": "不可用实体", "unit": "个"},
        "lights_on": {"label": "开着的灯", "unit": "个"},
        "switches_on": {"label": "开着的开关", "unit": "个"},
        "persons_home": {"label": "在家人数", "unit": "人"},
    }

    def __init__(self, device):
        super().__init__(device)
        self._access_token: str | None = None
        self._refresh_token: str | None = None
        self._expire_at = 0.0
        self._area_map: dict[str, str] = {}
        self._area_at = 0.0

    # ---------- 认证 ----------
    async def _login_flow(self) -> None:
        client_id = self.url + "/"
        redirect_uri = self.url + "/?auth_callback=1"
        c = self.client
        r = await c.post("/auth/login_flow", json={
            "client_id": client_id, "handler": ["homeassistant", None], "redirect_uri": redirect_uri})
        if r.status_code != 200:
            raise DriverError(f"HA 登录流程初始化失败 HTTP {r.status_code}")
        flow_id = r.json()["flow_id"]
        r = await c.post(f"/auth/login_flow/{flow_id}", json={
            "username": self.username, "password": self.password, "client_id": client_id})
        res = r.json()
        if res.get("type") != "create_entry":
            raise DriverError("HA 用户名或密码错误（或账号开启了两步验证，请改用长期访问令牌）")
        r = await c.post("/auth/token", data={
            "grant_type": "authorization_code", "code": res["result"], "client_id": client_id})
        if r.status_code != 200:
            raise DriverError("HA 获取令牌失败")
        self._save_token(r.json())

    def _save_token(self, t: dict) -> None:
        self._access_token = t["access_token"]
        self._refresh_token = t.get("refresh_token", self._refresh_token)
        self._expire_at = time.time() + int(t.get("expires_in", 1800)) - 60

    async def _token(self) -> str:
        if not self.username:
            return self.password
        if self._access_token and time.time() < self._expire_at:
            return self._access_token
        if self._refresh_token:
            r = await self.client.post("/auth/token", data={
                "grant_type": "refresh_token", "refresh_token": self._refresh_token,
                "client_id": self.url + "/"})
            if r.status_code == 200:
                self._save_token(r.json())
                return self._access_token  # type: ignore[return-value]
        await self._login_flow()
        return self._access_token  # type: ignore[return-value]

    async def _req(self, method: str, path: str, **kw) -> httpx.Response:
        try:
            headers = {"Authorization": f"Bearer {await self._token()}"}
            r = await self.client.request(method, path, headers=headers, **kw)
            if r.status_code == 401 and self.username:
                self._access_token = None
                self._expire_at = 0
                headers = {"Authorization": f"Bearer {await self._token()}"}
                r = await self.client.request(method, path, headers=headers, **kw)
        except httpx.HTTPError as e:
            raise DriverError(f"无法连接 Home Assistant: {e or type(e).__name__}") from e
        if r.status_code == 401:
            raise DriverError("Home Assistant 认证失败，请检查令牌")
        return r

    async def _fetch_areas(self) -> dict[str, str]:
        """通过 HA 内置 /api/template 一次性读取所有实体所属房间（Area），缓存 5 分钟。"""
        if self._area_map and time.time() - self._area_at < 300:
            return self._area_map
        tpl = (
            "{%- set ns = namespace(items=[]) -%}"
            "{%- for s in states -%}"
            "{%- set a = area_name(s.entity_id) -%}"
            "{%- if a -%}{%- set ns.items = ns.items + [(s.entity_id, a)] -%}{%- endif -%}"
            "{%- endfor -%}"
            "{{ dict(ns.items) | to_json }}"
        )
        try:
            r = await self._req("POST", "/api/template", json={"template": tpl})
            if r.status_code == 200:
                import json as _json
                data = _json.loads(r.text)
                if isinstance(data, dict):
                    self._area_map = {str(k): str(v) for k, v in data.items() if v}
                    self._area_at = time.time()
        except Exception:
            pass
        return self._area_map

    # ---------- 采集 ----------
    async def collect(self) -> dict[str, Any]:
        cfg = (await self._req("GET", "/api/config")).json()
        r = await self._req("GET", "/api/states")
        if r.status_code != 200:
            raise DriverError(f"获取状态失败 HTTP {r.status_code}")
        states = r.json()
        areas = await self._fetch_areas()

        domains = {d.strip() for d in str(self.options.get("domains") or DEFAULT_DOMAINS).split(",") if d.strip()}
        domains.add("weather")
        pinned = [p.strip() for p in str(self.options.get("pinned") or "").split(",") if p.strip()]

        entities = []
        unavailable = lights_on = switches_on = persons_home = 0
        for s in states:
            eid: str = s["entity_id"]
            domain = eid.split(".", 1)[0]
            st = s.get("state")
            if st in ("unavailable", "unknown") and domain not in ("scene", "button", "script"):
                unavailable += 1
            if domain == "light" and st == "on":
                lights_on += 1
            if domain == "switch" and st == "on":
                switches_on += 1
            if domain == "person" and st == "home":
                persons_home += 1
            if domain not in domains and eid not in pinned:
                continue
            attrs = s.get("attributes") or {}
            entities.append({
                "entity_id": eid,
                "domain": domain,
                "name": attrs.get("friendly_name") or eid,
                "area": areas.get(eid),
                "state": st,
                "unit": attrs.get("unit_of_measurement"),
                "device_class": attrs.get("device_class"),
                "last_changed": s.get("last_changed"),
                "attrs": {k: attrs[k] for k in KEEP_ATTRS if k in attrs},
            })

        entities.sort(key=lambda e: (e["domain"], e["name"]))
        return {
            "metrics": {
                "entities": len(states),
                "unavailable": unavailable,
                "lights_on": lights_on,
                "switches_on": switches_on,
                "persons_home": persons_home,
            },
            "data": {
                "version": cfg.get("version"),
                "location_name": cfg.get("location_name"),
                "pinned": pinned,
                "entities": entities,
            },
        }

    # ---------- 控制 ----------
    async def action(self, name: str, payload: dict[str, Any]) -> Any:
        if name != "call_service":
            return await super().action(name, payload)
        domain = payload.get("domain")
        service = payload.get("service")
        if not domain or not service:
            raise DriverError("缺少 domain / service")
        data = dict(payload.get("data") or {})
        if payload.get("entity_id"):
            data["entity_id"] = payload["entity_id"]
        r = await self._req("POST", f"/api/services/{domain}/{service}", json=data)
        if r.status_code >= 400:
            raise DriverError(f"调用服务失败 HTTP {r.status_code}: {r.text[:200]}")
        changed = r.json() if r.content else []
        return [{"entity_id": s["entity_id"], "state": s.get("state")} for s in changed]

