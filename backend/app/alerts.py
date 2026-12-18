"""告警规则评估。"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from . import db
from .drivers import DRIVERS
from .notify import send
from .security import decrypt

log = logging.getLogger("homewatch.alerts")

OPS = {
    ">": lambda a, b: a > b,
    ">=": lambda a, b: a >= b,
    "<": lambda a, b: a < b,
    "<=": lambda a, b: a <= b,
    "==": lambda a, b: a == b,
    "!=": lambda a, b: a != b,
}

# (rule_id, device_id) -> {"count": int, "firing": bool}
_state: dict[tuple[int, int], dict[str, Any]] = {}
_bg: set[asyncio.Task] = set()


def _init_state(rule_id: int, device_id: int) -> dict[str, Any]:
    key = (rule_id, device_id)
    if key not in _state:
        last = db.query_one("SELECT status FROM alert_events WHERE rule_id=? AND device_id=? ORDER BY id DESC LIMIT 1",
                            (rule_id, device_id))
        _state[key] = {"count": 0, "firing": bool(last and last["status"] == "firing")}
    return _state[key]


def reset_rule(rule_id: int) -> None:
    for k in [k for k in _state if k[0] == rule_id]:
        _state.pop(k, None)


def firing_list() -> list[tuple[int, int]]:
    return [k for k, v in _state.items() if v["firing"]]


def _fmt(v: float, unit: str) -> str:
    if unit == "B/s":
        for u in ("B/s", "KB/s", "MB/s", "GB/s"):
            if abs(v) < 1024:
                return f"{v:.1f}{u}"
            v /= 1024
        return f"{v:.1f}TB/s"
    if float(v).is_integer():
        return f"{int(v)}{unit}"
    return f"{v:.1f}{unit}"


async def notify_channels(channel_ids: list[int], title: str, content: str, level: str) -> None:
    if channel_ids:
        q = ",".join("?" * len(channel_ids))
        chans = db.query(f"SELECT * FROM channels WHERE enabled=1 AND id IN ({q})", channel_ids)
    else:
        chans = db.query("SELECT * FROM channels WHERE enabled=1")
    for ch in chans:
        try:
            cfg = json.loads(decrypt(ch["config"]) or "{}")
            await send(ch["type"], cfg, title, content, level)
        except Exception as e:  # noqa: BLE001
            log.warning("通知渠道 %s 发送失败: %s", ch["name"], e)


async def evaluate(device: dict[str, Any], online: bool, metrics: dict[str, float], error: str | None) -> None:
    rules = db.query("SELECT * FROM alert_rules WHERE enabled=1 AND (device_id IS NULL OR device_id=?)",
                     (device["id"],))
    drv = DRIVERS.get(device["type"])
    defs = drv.metrics if drv else {}
    values = dict(metrics)
    values["online"] = 1.0 if online else 0.0
    for rule in rules:
        metric = rule["metric"]
        if metric not in defs and metric != "online":
            continue
        val = values.get(metric)
        if val is None:
            # 离线时其它指标缺失，不改变状态
            continue
        st = _init_state(rule["id"], device["id"])
        hit = OPS.get(rule["op"], OPS[">"])(val, rule["threshold"])
        meta = defs.get(metric, {"label": metric, "unit": ""})
        if hit:
            st["count"] += 1
            if st["count"] >= max(1, rule["duration"]) and not st["firing"]:
                st["firing"] = True
                if metric == "online":
                    msg = f"设备「{device['name']}」离线：{error or '无响应'}"
                else:
                    msg = (f"设备「{device['name']}」{meta['label']} 当前 {_fmt(val, meta['unit'])}，"
                           f"触发条件 {rule['op']} {_fmt(rule['threshold'], meta['unit'])}")
                await _emit(rule, device, "firing", msg)
        else:
            st["count"] = 0
            if st["firing"]:
                st["firing"] = False
                if metric == "online":
                    msg = f"设备「{device['name']}」已恢复在线"
                else:
                    msg = f"设备「{device['name']}」{meta['label']} 已恢复正常，当前 {_fmt(val, meta['unit'])}"
                await _emit(rule, device, "resolved", msg)


async def _emit(rule: dict, device: dict, status: str, msg: str) -> None:
    db.execute("INSERT INTO alert_events(rule_id, device_id, ts, status, message) VALUES(?,?,?,?,?)",
               (rule["id"], device["id"], db.now(), status, msg))
    title = ("🔴 告警：" if status == "firing" else "🟢 恢复：") + rule["name"]
    log.info("%s %s", title, msg)
    try:
        ids = json.loads(rule.get("channel_ids") or "[]")
    except ValueError:
        ids = []
    t = asyncio.create_task(notify_channels(ids, title, msg, "critical" if status == "firing" else "info"))
    _bg.add(t)
    t.add_done_callback(_bg.discard)
