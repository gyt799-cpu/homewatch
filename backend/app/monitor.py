"""设备轮询调度器：每台设备一个协程，缓存最新状态、写入历史指标、触发告警评估。"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from typing import Any

from . import alerts, db
from .config import RETENTION_DAYS
from .drivers import DRIVERS, Driver, DriverError
from .security import decrypt

log = logging.getLogger("homewatch.monitor")

# 历史指标写库的最小间隔（秒），避免数据库膨胀
METRIC_SAVE_INTERVAL = int(os.getenv("HW_METRIC_SAVE_INTERVAL", "30"))


def load_device(device_id: int) -> dict[str, Any] | None:
    row = db.query_one("SELECT * FROM devices WHERE id=?", (device_id,))
    if not row:
        return None
    row["password"] = decrypt(row.pop("secret"))
    row["options"] = json.loads(row.get("options") or "{}")
    return row


class Monitor:
    def __init__(self) -> None:
        self.states: dict[int, dict[str, Any]] = {}
        self.drivers: dict[int, Driver] = {}
        self.tasks: dict[int, asyncio.Task] = {}
        self._last_save: dict[int, float] = {}
        self._wakeups: dict[int, asyncio.Event] = {}
        self._housekeeper: asyncio.Task | None = None

    async def start(self) -> None:
        for row in db.query("SELECT id FROM devices WHERE enabled=1"):
            await self.reload(row["id"])
        self._housekeeper = asyncio.create_task(self._housekeeping())

    async def stop(self) -> None:
        for dev_id in list(self.tasks):
            await self.remove(dev_id, keep_state=False)
        if self._housekeeper:
            self._housekeeper.cancel()

    async def remove(self, dev_id: int, keep_state: bool = False) -> None:
        t = self.tasks.pop(dev_id, None)
        if t:
            t.cancel()
            try:
                await t
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
        d = self.drivers.pop(dev_id, None)
        if d:
            try:
                await d.close()
            except Exception:  # noqa: BLE001
                pass
        if not keep_state:
            self.states.pop(dev_id, None)

    async def reload(self, dev_id: int) -> None:
        await self.remove(dev_id, keep_state=True)
        dev = load_device(dev_id)
        if not dev or not dev["enabled"] or dev["type"] not in DRIVERS:
            self.states.pop(dev_id, None)
            return
        drv = DRIVERS[dev["type"]](dev)
        self.drivers[dev_id] = drv
        self._wakeups[dev_id] = asyncio.Event()
        self.states.setdefault(dev_id, {"online": None, "error": None, "updated_at": None,
                                        "metrics": {}, "data": {}, "latency_ms": None})
        self.tasks[dev_id] = asyncio.create_task(self._loop(dev, drv))

    def refresh_now(self, dev_id: int) -> None:
        ev = self._wakeups.get(dev_id)
        if ev:
            ev.set()

    async def _loop(self, dev: dict[str, Any], drv: Driver) -> None:
        dev_id = dev["id"]
        interval = max(3, int(dev.get("interval") or 10))
        while True:
            t0 = time.perf_counter()
            try:
                res = await asyncio.wait_for(drv.collect(), timeout=max(30, interval * 2))
                metrics = {k: float(v) for k, v in (res.get("metrics") or {}).items() if v is not None}
                self.states[dev_id] = {
                    "online": True, "error": None, "updated_at": db.now(),
                    "metrics": metrics, "data": res.get("data") or {},
                    "latency_ms": round((time.perf_counter() - t0) * 1000),
                }
                online, err = True, None
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                err = str(e) if isinstance(e, DriverError) else f"{type(e).__name__}: {e}"
                if isinstance(e, asyncio.TimeoutError):
                    err = "采集超时"
                if not isinstance(e, DriverError):
                    log.exception("设备 %s 采集异常", dev["name"])
                prev = self.states.get(dev_id, {})
                self.states[dev_id] = {**prev, "online": False, "error": err, "updated_at": db.now(),
                                       "metrics": {}, "latency_ms": None}
                metrics, online = {}, False
                # 出错后重建连接
                try:
                    await drv.close()
                except Exception:  # noqa: BLE001
                    pass

            self._save_metrics(dev_id, online, metrics)
            try:
                await alerts.evaluate(dev, online, metrics, err)
            except Exception:  # noqa: BLE001
                log.exception("告警评估失败")

            ev = self._wakeups.get(dev_id)
            try:
                if ev:
                    await asyncio.wait_for(ev.wait(), timeout=interval)
                    ev.clear()
                else:
                    await asyncio.sleep(interval)
            except asyncio.TimeoutError:
                pass

    def _save_metrics(self, dev_id: int, online: bool, metrics: dict[str, float]) -> None:
        now = time.time()
        if now - self._last_save.get(dev_id, 0) < METRIC_SAVE_INTERVAL:
            return
        self._last_save[dev_id] = now
        ts = int(now)
        rows = [(dev_id, ts, "online", 1.0 if online else 0.0)]
        rows += [(dev_id, ts, k, v) for k, v in metrics.items()]
        db.executemany("INSERT INTO metrics(device_id, ts, key, value) VALUES(?,?,?,?)", rows)

    async def _housekeeping(self) -> None:
        while True:
            try:
                cutoff = db.now() - RETENTION_DAYS * 86400
                db.execute("DELETE FROM metrics WHERE ts < ?", (cutoff,))
                db.execute("DELETE FROM alert_events WHERE ts < ?", (db.now() - 90 * 86400,))
            except Exception:  # noqa: BLE001
                log.exception("清理历史数据失败")
            await asyncio.sleep(3600)


monitor = Monitor()
