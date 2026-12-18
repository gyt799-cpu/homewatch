"""设备驱动基类。新增设备类型时继承 Driver 并在 drivers/__init__.py 注册即可。"""
from __future__ import annotations

from typing import Any

import httpx


class DriverError(Exception):
    """采集失败时抛出，消息会展示在前端。"""


class Driver:
    type: str = ""
    label: str = ""
    icon: str = "device"
    description: str = ""
    # 基础字段的展示配置（url/username/password 三个固定列）
    url_label = "地址"
    url_placeholder = "http://192.168.1.10"
    username_label = "用户名"
    username_required = False
    password_label = "密码"
    password_required = False
    help: str = ""
    # 额外选项字段，存储在 options JSON 中
    option_fields: list[dict[str, Any]] = []
    # 该类型会产生的指标：key -> {label, unit}
    metrics: dict[str, dict[str, str]] = {}

    def __init__(self, device: dict[str, Any]):
        self.device = device
        self.url: str = device["url"].rstrip("/")
        if not self.url.startswith(("http://", "https://", "ssh://")) and self.type != "fnos":
            self.url = "http://" + self.url
        self.username: str = device.get("username") or ""
        self.password: str = device.get("password") or ""
        self.options: dict[str, Any] = device.get("options") or {}
        self._client: httpx.AsyncClient | None = None

    # ---------- HTTP ----------
    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(base_url=self.url, verify=False, timeout=10.0,
                                             follow_redirects=True)
        return self._client

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    # ---------- 需要子类实现 ----------
    async def collect(self) -> dict[str, Any]:
        """返回 {"metrics": {key: float}, "data": {...任意详情}}，失败抛 DriverError。"""
        raise NotImplementedError

    async def action(self, name: str, payload: dict[str, Any]) -> Any:
        raise DriverError(f"不支持的操作: {name}")

    @classmethod
    def schema(cls) -> dict[str, Any]:
        return {
            "type": cls.type,
            "label": cls.label,
            "icon": cls.icon,
            "description": cls.description,
            "help": cls.help,
            "fields": {
                "url": {"label": cls.url_label, "placeholder": cls.url_placeholder},
                "username": {"label": cls.username_label, "required": cls.username_required},
                "password": {"label": cls.password_label, "required": cls.password_required},
            },
            "option_fields": cls.option_fields,
            "metrics": cls.metrics,
        }


def to_float(v: Any, default: float | None = None) -> float | None:
    """宽松地把 '12%' / '3.5' / 12 转成 float。"""
    if v is None:
        return default
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).strip().rstrip("%").strip())
    except ValueError:
        return default
