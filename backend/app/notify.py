"""告警通知渠道。"""
from __future__ import annotations

import base64
import hashlib
import hmac
import time
import urllib.parse
from typing import Any

import httpx

CHANNEL_TYPES: dict[str, dict[str, Any]] = {
    "webhook": {"label": "通用 Webhook", "fields": [
        {"key": "url", "label": "URL", "required": True},
    ], "help": "以 POST JSON 发送：{title, content, level, ts}"},
    "bark": {"label": "Bark（iOS）", "fields": [
        {"key": "server", "label": "服务器", "default": "https://api.day.app"},
        {"key": "key", "label": "Device Key", "required": True},
    ]},
    "serverchan": {"label": "Server酱", "fields": [
        {"key": "sendkey", "label": "SendKey", "required": True},
    ]},
    "pushplus": {"label": "PushPlus", "fields": [
        {"key": "token", "label": "Token", "required": True},
    ]},
    "telegram": {"label": "Telegram", "fields": [
        {"key": "bot_token", "label": "Bot Token", "required": True},
        {"key": "chat_id", "label": "Chat ID", "required": True},
        {"key": "api_base", "label": "API 地址（可填反代）", "default": "https://api.telegram.org"},
    ]},
    "wecom": {"label": "企业微信群机器人", "fields": [
        {"key": "url", "label": "Webhook 地址", "required": True},
    ]},
    "dingtalk": {"label": "钉钉群机器人", "fields": [
        {"key": "url", "label": "Webhook 地址", "required": True},
        {"key": "secret", "label": "加签密钥（可选）"},
    ]},
    "feishu": {"label": "飞书群机器人", "fields": [
        {"key": "url", "label": "Webhook 地址", "required": True},
    ]},
}


async def send(ch_type: str, cfg: dict[str, Any], title: str, content: str, level: str = "warning") -> None:
    """发送通知，失败抛异常。"""
    text = f"{title}\n{content}"
    async with httpx.AsyncClient(timeout=10) as c:
        if ch_type == "webhook":
            r = await c.post(cfg["url"], json={"title": title, "content": content, "level": level,
                                               "ts": int(time.time())})
        elif ch_type == "bark":
            server = (cfg.get("server") or "https://api.day.app").rstrip("/")
            r = await c.post(f"{server}/{cfg['key']}", json={"title": title, "body": content, "group": "HomeWatch"})
        elif ch_type == "serverchan":
            key = cfg["sendkey"]
            url = f"https://sctapi.ftqq.com/{key}.send"
            if key.startswith("sctp"):
                num = "".join(ch for ch in key[4:].split("t")[0] if ch.isdigit())
                url = f"https://{num}.push.ft07.com/send/{key}.send"
            r = await c.post(url, data={"title": title, "desp": content})
        elif ch_type == "pushplus":
            r = await c.post("https://www.pushplus.plus/send",
                             json={"token": cfg["token"], "title": title, "content": content})
        elif ch_type == "telegram":
            base = (cfg.get("api_base") or "https://api.telegram.org").rstrip("/")
            r = await c.post(f"{base}/bot{cfg['bot_token']}/sendMessage",
                             json={"chat_id": cfg["chat_id"], "text": text})
        elif ch_type == "wecom":
            r = await c.post(cfg["url"], json={"msgtype": "text", "text": {"content": text}})
        elif ch_type == "dingtalk":
            url = cfg["url"]
            if cfg.get("secret"):
                ts = str(int(time.time() * 1000))
                sign = base64.b64encode(hmac.new(cfg["secret"].encode(), f"{ts}\n{cfg['secret']}".encode(),
                                                 hashlib.sha256).digest()).decode()
                url += f"&timestamp={ts}&sign={urllib.parse.quote_plus(sign)}"
            r = await c.post(url, json={"msgtype": "text", "text": {"content": text}})
        elif ch_type == "feishu":
            r = await c.post(cfg["url"], json={"msg_type": "text", "content": {"text": text}})
        else:
            raise ValueError(f"未知通知类型 {ch_type}")
        if r.status_code >= 400:
            raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
