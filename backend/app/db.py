"""SQLite 数据访问层（轻量封装，单文件数据库，线程安全）。"""
import json
import sqlite3
import threading
import time
from typing import Any

from .config import ADMIN_PASSWORD, ADMIN_USER, DB_PATH
from .security import hash_password

_lock = threading.RLock()
_conn = sqlite3.connect(DB_PATH, check_same_thread=False, isolation_level=None)
_conn.row_factory = sqlite3.Row
_conn.execute("PRAGMA journal_mode=WAL")
_conn.execute("PRAGMA synchronous=NORMAL")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    username TEXT PRIMARY KEY,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'admin'
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS devices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    type TEXT NOT NULL,
    url TEXT NOT NULL,
    username TEXT DEFAULT '',
    secret TEXT DEFAULT '',
    options TEXT DEFAULT '{}',
    interval INTEGER DEFAULT 10,
    enabled INTEGER DEFAULT 1,
    sort INTEGER DEFAULT 0,
    created_at INTEGER
);
CREATE TABLE IF NOT EXISTS metrics (
    device_id INTEGER NOT NULL,
    ts INTEGER NOT NULL,
    key TEXT NOT NULL,
    value REAL
);
CREATE INDEX IF NOT EXISTS idx_metrics ON metrics(device_id, key, ts);
CREATE INDEX IF NOT EXISTS idx_metrics_ts ON metrics(ts);
CREATE TABLE IF NOT EXISTS channels (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    type TEXT NOT NULL,
    config TEXT DEFAULT '',
    enabled INTEGER DEFAULT 1
);
CREATE TABLE IF NOT EXISTS alert_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    device_id INTEGER,
    metric TEXT NOT NULL,
    op TEXT NOT NULL DEFAULT '>',
    threshold REAL DEFAULT 0,
    duration INTEGER DEFAULT 1,
    channel_ids TEXT DEFAULT '[]',
    enabled INTEGER DEFAULT 1
);
CREATE TABLE IF NOT EXISTS alert_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rule_id INTEGER,
    device_id INTEGER,
    ts INTEGER NOT NULL,
    status TEXT NOT NULL,
    message TEXT
);
CREATE INDEX IF NOT EXISTS idx_alert_events_ts ON alert_events(ts);
"""


def init_db() -> None:
    with _lock:
        _conn.executescript(SCHEMA)
        # 兼容旧库：自动补充 users.role 列（已有用户默认管理员）
        cols = {r["name"] for r in query("PRAGMA table_info(users)")}
        if "role" not in cols:
            execute("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'admin'")
        if not query("SELECT 1 FROM users LIMIT 1"):
            execute("INSERT INTO users(username, password_hash, role) VALUES(?, ?, 'admin')",
                    (ADMIN_USER, hash_password(ADMIN_PASSWORD)))
        if not query("SELECT 1 FROM alert_rules LIMIT 1"):
            # 默认规则：任意设备离线
            execute("INSERT INTO alert_rules(name, device_id, metric, op, threshold, duration, channel_ids) "
                    "VALUES('设备离线', NULL, 'online', '<', 1, 3, '[]')")


def query(sql: str, params: tuple | list = ()) -> list[dict[str, Any]]:
    with _lock:
        cur = _conn.execute(sql, params)
        return [dict(r) for r in cur.fetchall()]


def query_one(sql: str, params: tuple | list = ()) -> dict[str, Any] | None:
    rows = query(sql, params)
    return rows[0] if rows else None


def execute(sql: str, params: tuple | list = ()) -> int:
    with _lock:
        cur = _conn.execute(sql, params)
        return cur.lastrowid or cur.rowcount


def executemany(sql: str, seq: list) -> None:
    with _lock:
        _conn.execute("BEGIN")
        try:
            _conn.executemany(sql, seq)
            _conn.execute("COMMIT")
        except Exception:
            _conn.execute("ROLLBACK")
            raise


def get_setting(key: str, default: Any = None) -> Any:
    row = query_one("SELECT value FROM settings WHERE key=?", (key,))
    if not row:
        return default
    try:
        return json.loads(row["value"])
    except Exception:
        return row["value"]


def set_setting(key: str, value: Any) -> None:
    execute("INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, json.dumps(value, ensure_ascii=False)))


def now() -> int:
    return int(time.time())
