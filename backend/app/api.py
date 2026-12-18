"""HTTP API。"""
from __future__ import annotations

import asyncio
import inspect
import json
import re
import ssl
import time
from typing import Any

import websockets
from fastapi import APIRouter, Depends, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from . import alerts, config, db, wireguard
from .weather import WeatherError, fetch_weather, geocode
from .drivers import DRIVERS, DriverError
from .drivers.frigate import FrigateDriver
from .monitor import METRIC_SAVE_INTERVAL, load_device, monitor
from .notify import CHANNEL_TYPES, send
from .security import (decrypt, encrypt, hash_password, issue_token, parse_token,
                       verify_password)

COOKIE = "hw_token"
router = APIRouter(prefix="/api")


# ====================== 鉴权与角色 ======================
def current_user_info(request: Request) -> dict[str, Any]:
    token = request.cookies.get(COOKIE)
    auth = request.headers.get("authorization", "")
    if not token and auth.lower().startswith("bearer "):
        token = auth[7:]
    payload = parse_token(token or "")
    if not payload:
        raise HTTPException(401, "未登录")
    user = db.query_one("SELECT * FROM users WHERE username=?", (payload["u"],))
    if not user or user["password_hash"][-8:] != payload.get("v"):
        raise HTTPException(401, "登录已失效")
    return {"username": user["username"], "role": user.get("role") or "admin"}


def current_user(request: Request) -> str:
    return current_user_info(request)["username"]


def require_admin(request: Request) -> str:
    info = current_user_info(request)
    if info["role"] != "admin":
        raise HTTPException(403, "需要管理员权限")
    return info["username"]


def verify_media_auth(request: Request, mtoken: str | None = None) -> str:
    """媒体流鉴权：兼容 Cookie、Bearer，以及手机原生播放器不带 Cookie 时的签名令牌。"""
    tok = mtoken or request.query_params.get("mt") or request.cookies.get(COOKIE) or ""
    if not tok:
        auth = request.headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            tok = auth[7:]
    payload = parse_token(tok)
    if not payload:
        raise HTTPException(401, "未登录或媒体令牌已过期")
    user = db.query_one("SELECT * FROM users WHERE username=?", (payload["u"],))
    if not user or user["password_hash"][-8:] != payload.get("v"):
        raise HTTPException(401, "未登录或令牌无效")
    return user["username"]


auth_dep = Depends(current_user)
admin_dep = Depends(require_admin)
_fails: dict[str, list[float]] = {}


@router.get("/auth/media-token")
def get_media_token(request: Request):
    """签发供手机端原生 HLS / MP4 播放器使用的媒体访问令牌（避免手机播放器丢 Cookie 报 401）。"""
    info = current_user_info(request)
    user = db.query_one("SELECT * FROM users WHERE username=?", (info["username"],))
    return {"token": issue_token(user["username"], user["password_hash"])}


class LoginIn(BaseModel):
    username: str
    password: str


@router.post("/auth/login")
def login(body: LoginIn, request: Request, response: Response):
    ip = request.client.host if request.client else "?"
    recent = [t for t in _fails.get(ip, []) if time.time() - t < 300]
    if len(recent) >= 5:
        raise HTTPException(429, "失败次数过多，请 5 分钟后再试")
    user = db.query_one("SELECT * FROM users WHERE username=?", (body.username,))
    if not user or not verify_password(body.password, user["password_hash"]):
        recent.append(time.time())
        _fails[ip] = recent
        raise HTTPException(400, "用户名或密码错误")
    _fails.pop(ip, None)
    token = issue_token(user["username"], user["password_hash"])
    response.set_cookie(COOKIE, token, httponly=True, samesite="lax", max_age=86400 * 30)
    role = user.get("role") or "admin"
    default_pwd = role == "admin" and verify_password("admin", user["password_hash"])
    return {"username": user["username"], "role": role, "token": token, "default_password": default_pwd}


@router.post("/auth/logout")
def logout(response: Response):
    response.delete_cookie(COOKIE)
    return {"ok": True}


@router.get("/auth/me")
def me(user: str = auth_dep):
    row = db.query_one("SELECT username, password_hash, role FROM users WHERE username=?", (user,))
    role = (row.get("role") if row else None) or "admin"
    return {
        "username": user,
        "role": role,
        "default_password": role == "admin" and verify_password("admin", row["password_hash"]),
    }


# ====================== 账号管理（仅管理员） ======================
class UserCreateIn(BaseModel):
    username: str = Field(min_length=2, max_length=32)
    password: str = Field(min_length=4, max_length=128)
    role: str = "user"


class UserUpdateIn(BaseModel):
    password: str | None = None
    role: str | None = None


@router.get("/users")
def list_users(_: str = admin_dep):
    rows = db.query("SELECT username, role FROM users ORDER BY CASE WHEN role='admin' THEN 0 ELSE 1 END, username")
    return [{"username": r["username"], "role": r.get("role") or "admin"} for r in rows]


@router.post("/users")
def create_user(body: UserCreateIn, _: str = admin_dep):
    uname = body.username.strip()
    if not uname or "/" in uname or " " in uname:
        raise HTTPException(400, "用户名不能包含空格或斜杠")
    if body.role not in ("admin", "user"):
        raise HTTPException(400, "角色仅支持 admin 或 user")
    if db.query_one("SELECT 1 FROM users WHERE username=?", (uname,)):
        raise HTTPException(400, f"账号「{uname}」已存在")
    db.execute("INSERT INTO users(username, password_hash, role) VALUES(?, ?, ?)",
               (uname, hash_password(body.password), body.role))
    return {"ok": True, "username": uname, "role": body.role}


@router.put("/users/{uname}")
def update_user(uname: str, body: UserUpdateIn, actor: str = admin_dep):
    row = db.query_one("SELECT * FROM users WHERE username=?", (uname,))
    if not row:
        raise HTTPException(404, "账号不存在")
    new_role = body.role if body.role in ("admin", "user") else (row.get("role") or "admin")
    if (row.get("role") or "admin") == "admin" and new_role != "admin":
        admins = db.query("SELECT username FROM users WHERE role='admin'")
        if len(admins) <= 1:
            raise HTTPException(400, "至少需要保留一个管理员账号")
    new_hash = row["password_hash"]
    if body.password is not None and body.password != "":
        if len(body.password) < 4:
            raise HTTPException(400, "密码至少 4 位")
        new_hash = hash_password(body.password)
    db.execute("UPDATE users SET password_hash=?, role=? WHERE username=?", (new_hash, new_role, uname))
    return {"ok": True, "username": uname, "role": new_role, "self_updated": uname == actor}


@router.delete("/users/{uname}")
def delete_user(uname: str, actor: str = admin_dep):
    if uname == actor:
        raise HTTPException(400, "不能删除当前登录的账号")
    row = db.query_one("SELECT * FROM users WHERE username=?", (uname,))
    if not row:
        raise HTTPException(404, "账号不存在")
    if (row.get("role") or "admin") == "admin":
        admins = db.query("SELECT username FROM users WHERE role='admin'")
        if len(admins) <= 1:
            raise HTTPException(400, "至少需要保留一个管理员账号")
    db.execute("DELETE FROM users WHERE username=?", (uname,))
    return {"ok": True}


# ====================== 内置城市天气 ======================
class WeatherSettingIn(BaseModel):
    city: str = ""


@router.get("/weather")
async def get_weather(city: str | None = None, force: bool = False, _: str = auth_dep):
    target = (city if city is not None else str(db.get_setting("weather_city", "") or "")).strip()
    if not target:
        return {"enabled": False, "city": ""}
    try:
        return await fetch_weather(target, force=force)
    except WeatherError as e:
        return {"enabled": True, "city": target, "error": str(e)}


@router.put("/settings/weather")
async def save_weather_setting(body: WeatherSettingIn, _: str = admin_dep):
    city = body.city.strip()
    if not city:
        db.set_setting("weather_city", "")
        db.set_setting("weather_geo", None)
        return {"ok": True, "enabled": False, "city": ""}
    try:
        geo = await geocode(city)
        data = await fetch_weather(city, force=True, geo=geo)
    except WeatherError as e:
        raise HTTPException(400, str(e)) from e
    db.set_setting("weather_city", city)
    db.set_setting("weather_geo", {**geo, "query": city})
    return {"ok": True, **data}


class PasswordIn(BaseModel):
    old_password: str
    new_password: str = Field(min_length=6)
    new_username: str | None = None


@router.post("/auth/password")
def change_password(body: PasswordIn, response: Response, user: str = auth_dep):
    row = db.query_one("SELECT * FROM users WHERE username=?", (user,))
    if not verify_password(body.old_password, row["password_hash"]):
        raise HTTPException(400, "原密码错误")
    new_user = (body.new_username or user).strip() or user
    if new_user != user and db.query_one("SELECT 1 FROM users WHERE username=?", (new_user,)):
        raise HTTPException(400, f"用户名「{new_user}」已被占用")
    h = hash_password(body.new_password)
    db.execute("UPDATE users SET username=?, password_hash=? WHERE username=?", (new_user, h, user))
    response.set_cookie(COOKIE, issue_token(new_user, h), httponly=True, samesite="lax", max_age=86400 * 30)
    return {"ok": True, "username": new_user}


# ====================== 元数据 ======================
@router.get("/meta")
def meta(_: str = auth_dep):
    return {
        "drivers": [d.schema() for d in DRIVERS.values()],
        "channel_types": CHANNEL_TYPES,
        "ops": list(alerts.OPS.keys()),
    }


# ====================== 设备管理 ======================
class DeviceIn(BaseModel):
    name: str
    type: str
    url: str
    username: str = ""
    password: str = ""
    options: dict[str, Any] = {}
    interval: int = 10
    enabled: bool = True


def _public_device(row: dict) -> dict:
    return {
        "id": row["id"], "name": row["name"], "type": row["type"], "url": row["url"],
        "username": row["username"], "has_password": bool(row.get("secret")),
        "options": json.loads(row.get("options") or "{}"), "interval": row["interval"],
        "enabled": bool(row["enabled"]), "sort": row["sort"],
    }


@router.get("/devices")
def list_devices(_: str = admin_dep):
    return [_public_device(r) for r in db.query("SELECT * FROM devices ORDER BY sort, id")]


def _check_type(t: str) -> None:
    if t not in DRIVERS:
        raise HTTPException(400, f"不支持的设备类型 {t}")


@router.post("/devices")
async def create_device(body: DeviceIn, _: str = admin_dep):
    _check_type(body.type)
    sort = (db.query_one("SELECT MAX(sort) m FROM devices") or {}).get("m") or 0
    dev_id = db.execute(
        "INSERT INTO devices(name, type, url, username, secret, options, interval, enabled, sort, created_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?)",
        (body.name, body.type, body.url.strip(), body.username.strip(), encrypt(body.password),
         json.dumps(body.options, ensure_ascii=False), max(3, body.interval), int(body.enabled), sort + 1, db.now()))
    await monitor.reload(dev_id)
    return {"id": dev_id}


@router.put("/devices/{dev_id}")
async def update_device(dev_id: int, body: DeviceIn, _: str = admin_dep):
    _check_type(body.type)
    row = db.query_one("SELECT * FROM devices WHERE id=?", (dev_id,))
    if not row:
        raise HTTPException(404, "设备不存在")
    secret = encrypt(body.password) if body.password else row["secret"]
    db.execute("UPDATE devices SET name=?, type=?, url=?, username=?, secret=?, options=?, interval=?, enabled=? "
               "WHERE id=?",
               (body.name, body.type, body.url.strip(), body.username.strip(), secret,
                json.dumps(body.options, ensure_ascii=False), max(3, body.interval), int(body.enabled), dev_id))
    await monitor.reload(dev_id)
    return {"ok": True}


@router.patch("/devices/{dev_id}/options")
async def patch_options(dev_id: int, body: dict[str, Any], _: str = admin_dep):
    row = db.query_one("SELECT options FROM devices WHERE id=?", (dev_id,))
    if not row:
        raise HTTPException(404, "设备不存在")
    opts = json.loads(row["options"] or "{}")
    opts.update(body)
    db.execute("UPDATE devices SET options=? WHERE id=?", (json.dumps(opts, ensure_ascii=False), dev_id))
    drv = monitor.drivers.get(dev_id)
    if drv:  # 不重建连接，直接更新选项并立即刷新
        drv.options = opts
        monitor.refresh_now(dev_id)
    return {"ok": True, "options": opts}


@router.delete("/devices/{dev_id}")
async def delete_device(dev_id: int, _: str = admin_dep):
    await monitor.remove(dev_id)
    db.execute("DELETE FROM devices WHERE id=?", (dev_id,))
    db.execute("DELETE FROM metrics WHERE device_id=?", (dev_id,))
    db.execute("DELETE FROM alert_rules WHERE device_id=?", (dev_id,))
    return {"ok": True}


@router.post("/devices/order")
def reorder(ids: list[int], _: str = admin_dep):
    for i, dev_id in enumerate(ids):
        db.execute("UPDATE devices SET sort=? WHERE id=?", (i, dev_id))
    return {"ok": True}


class TestIn(DeviceIn):
    id: int | None = None
    name: str = "test"


@router.post("/devices/test")
async def test_device(body: TestIn, _: str = admin_dep):
    _check_type(body.type)
    dev = body.model_dump()
    if body.id and not body.password:
        stored = load_device(body.id)
        if stored:
            dev["password"] = stored["password"]
    drv = DRIVERS[body.type](dev)
    t0 = time.perf_counter()
    try:
        res = await drv.collect()
    except DriverError as e:
        return {"ok": False, "error": str(e)}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}
    finally:
        await drv.close()
    return {"ok": True, "latency_ms": round((time.perf_counter() - t0) * 1000), "metrics": res.get("metrics")}


@router.post("/devices/{dev_id}/refresh")
def refresh(dev_id: int, _: str = auth_dep):
    monitor.refresh_now(dev_id)
    return {"ok": True}


# ====================== 状态 ======================
def _summary(dev_type: str, data: dict) -> dict:
    """首页拓扑大屏所需的精简数据。"""
    if dev_type == "frigate":
        return {"version": data.get("version"), "uptime": data.get("uptime"),
                "cameras": data.get("cameras", []), "events": data.get("events", [])[:60]}
    if dev_type == "homeassistant":
        pinned = data.get("pinned") or []
        all_ents = data.get("entities", [])
        ents = {e["entity_id"]: e for e in all_ents}
        pinned_list = [ents[p] for p in pinned if p in ents]
        # 未置顶时，自动挑选若干已开启或可控制的常用实体作为首页下挂预览
        highlights = []
        if not pinned_list:
            ctrl = [e for e in all_ents if e["domain"] in ("light", "switch", "climate", "fan", "cover", "lock")
                    and e.get("state") not in ("unavailable", "unknown")]
            ctrl.sort(key=lambda e: (e.get("state") != "on", e["domain"], e["name"]))
            highlights = ctrl[:8]
        return {"version": data.get("version"), "location_name": data.get("location_name"),
                "pinned": pinned_list, "highlights": highlights}
    if dev_type == "ikuai":
        return {k: data.get(k) for k in ("hostname", "version", "model", "uptime", "wans", "online_wired",
                                         "online_wireless", "total_up", "total_down")} | {
            "clients": (data.get("clients") or [])[:20],
        }
    if dev_type == "fnos":
        return {k: data.get(k) for k in ("hostname", "os", "cpu_model", "cpu_count", "uptime", "filesystems",
                                         "mem_total", "mem_used", "load", "smart")} | {
            "containers": (data.get("containers") or [])[:20],
        }
    return {}


@router.get("/overview")
def overview(_: str = auth_dep):
    out = []
    firing = alerts.firing_list()
    for row in db.query("SELECT * FROM devices ORDER BY sort, id"):
        st = monitor.states.get(row["id"], {})
        out.append({
            **_public_device(row),
            "online": st.get("online"),
            "error": st.get("error"),
            "updated_at": st.get("updated_at"),
            "latency_ms": st.get("latency_ms"),
            "metrics": st.get("metrics", {}),
            "summary": _summary(row["type"], st.get("data") or {}),
            "alerts": sum(1 for r, d in firing if d == row["id"]),
        })
    return {"devices": out, "server_time": db.now(), "active_alerts": len(firing), "https_port": config.ACTIVE_HTTPS_PORT}


@router.get("/devices/{dev_id}/state")
def device_state(dev_id: int, _: str = auth_dep):
    row = db.query_one("SELECT * FROM devices WHERE id=?", (dev_id,))
    if not row:
        raise HTTPException(404, "设备不存在")
    return {**_public_device(row), **monitor.states.get(dev_id, {})}


@router.get("/devices/{dev_id}/history")
def history(dev_id: int, keys: str, range: int = 3600, _: str = auth_dep):  # noqa: A002
    key_list = [k for k in keys.split(",") if k][:12]
    if not key_list:
        return {}
    since = db.now() - max(300, min(range, 90 * 86400))
    bucket = max(METRIC_SAVE_INTERVAL, range // 360)
    q = ",".join("?" * len(key_list))
    rows = db.query(
        f"SELECT key, (ts / ?) * ? AS t, AVG(value) AS v FROM metrics "
        f"WHERE device_id=? AND ts>=? AND key IN ({q}) GROUP BY key, t ORDER BY t",
        [bucket, bucket, dev_id, since, *key_list])
    res: dict[str, list] = {k: [] for k in key_list}
    for r in rows:
        res[r["key"]].append([r["t"] * 1000, round(r["v"], 2)])
    return res


class ActionIn(BaseModel):
    name: str
    payload: dict[str, Any] = {}


@router.post("/devices/{dev_id}/action")
async def device_action(dev_id: int, body: ActionIn, _: str = auth_dep):
    drv = monitor.drivers.get(dev_id)
    if not drv:
        raise HTTPException(404, "设备未启用")
    try:
        res = await drv.action(body.name, body.payload)
    except DriverError as e:
        raise HTTPException(400, str(e)) from e
    monitor.refresh_now(dev_id)
    return {"ok": True, "result": res}


# ====================== Frigate 媒体代理 ======================
def _frigate(dev_id: int) -> FrigateDriver:
    drv = monitor.drivers.get(dev_id)
    if not isinstance(drv, FrigateDriver):
        raise HTTPException(404, "Frigate 设备不存在或未启用")
    return drv


def _safe(name: str) -> str:
    if "/" in name or ".." in name:
        raise HTTPException(400, "非法参数")
    return name


@router.get("/frigate/{dev_id}/camera/{cam}/latest.jpg")
async def frigate_latest(dev_id: int, cam: str, h: int = 360, _: str = auth_dep):
    try:
        content, ctype = await _frigate(dev_id).fetch_image(f"/api/{_safe(cam)}/latest.jpg", {"h": h})
    except DriverError as e:
        raise HTTPException(502, str(e)) from e
    return Response(content, media_type=ctype, headers={"Cache-Control": "no-store"})


@router.get("/frigate/{dev_id}/camera/{cam}/stream")
async def frigate_stream(dev_id: int, cam: str, h: int = 480, fps: int = 5, _: str = auth_dep):
    try:
        gen, ctype = await _frigate(dev_id).stream(f"/api/{_safe(cam)}", {"h": h, "fps": fps})
    except DriverError as e:
        raise HTTPException(502, str(e)) from e
    return StreamingResponse(gen, media_type=ctype, headers={"Cache-Control": "no-store"})


@router.get("/frigate/{dev_id}/event/{event_id}/{kind}")
async def frigate_event_media(dev_id: int, event_id: str, kind: str, request: Request, _: str = auth_dep):
    if kind not in ("snapshot.jpg", "thumbnail.jpg", "clip.mp4"):
        raise HTTPException(400, "非法参数")
    drv = _frigate(dev_id)
    path = f"/api/events/{_safe(event_id)}/{kind}"
    try:
        if kind == "clip.mp4":
            gen, status, headers = await drv.stream_media(path, range_header=request.headers.get("range"))
            return StreamingResponse(gen, status_code=status, headers=headers, media_type=headers.get("Content-Type", "video/mp4"))
        content, ctype = await drv.fetch_image(path)
    except DriverError as e:
        raise HTTPException(502, str(e)) from e
    return Response(content, media_type=ctype, headers={"Cache-Control": "max-age=86400"})


@router.get("/frigate/{dev_id}/events")
async def frigate_events_query(
    dev_id: int,
    camera: str | None = None,
    labels: str | None = None,
    after: int | None = None,
    before: int | None = None,
    limit: int = 80,
    _: str = auth_dep,
):
    """按目标类别（人/车/动物）、摄像头与时间范围查询 Frigate 识别事件。"""
    drv = _frigate(dev_id)
    params: dict[str, Any] = {"limit": max(1, min(limit, 200))}
    if camera:
        params["cameras"] = _safe(camera)
    if labels:
        params["labels"] = labels
    if after is not None:
        params["after"] = after
    if before is not None:
        params["before"] = before
    try:
        raw = await drv.fetch_json("/api/events", params=params)
    except DriverError as e:
        raise HTTPException(502, str(e)) from e
    out = []
    for e in (raw if isinstance(raw, list) else []):
        score = e.get("top_score") or (e.get("data") or {}).get("top_score") or (e.get("data") or {}).get("score")
        out.append({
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
    return out


@router.get("/frigate/{dev_id}/camera/{cam}/recordings/summary")
async def frigate_recordings_summary(dev_id: int, cam: str, tz: str = "Asia/Shanghai", _: str = auth_dep):
    """获取摄像头按天/小时统计的录像摘要。"""
    drv = _frigate(dev_id)
    safe_cam = _safe(cam)
    try:
        data = await drv.fetch_json(f"/api/{safe_cam}/recordings/summary", params={"timezone": tz})
    except DriverError:
        try:
            data = await drv.fetch_json("/api/recordings/summary", params={"cameras": safe_cam, "timezone": tz})
        except DriverError as e:
            raise HTTPException(502, str(e)) from e
    return data if isinstance(data, list) else []


@router.get("/frigate/{dev_id}/camera/{cam}/recordings")
async def frigate_recordings_segments(dev_id: int, cam: str, after: int, before: int, _: str = auth_dep):
    """获取指定时间段内的录像片段列表。"""
    drv = _frigate(dev_id)
    try:
        data = await drv.fetch_json(f"/api/{_safe(cam)}/recordings", params={"after": after, "before": before})
    except DriverError as e:
        raise HTTPException(502, str(e)) from e
    return data if isinstance(data, list) else []


@router.get("/frigate/{dev_id}/camera/{cam}/previews")
async def frigate_camera_previews(dev_id: int, cam: str, after: int, before: int, _: str = auth_dep):
    """聚合 Frigate 原生回放预览数据（按小时 preview MP4、最新未归档 WebP 帧、动态波形与警报区段）。"""
    drv = _frigate(dev_id)
    safe_cam = _safe(cam)

    async def _safe_get(path: str, params: dict | None = None):
        try:
            return await drv.fetch_json(path, params=params)
        except Exception:
            return []

    frame_after = max(after, before - 4500)
    raw_previews, raw_frames, raw_motion, raw_reviews = await asyncio.gather(
        _safe_get(f"/api/preview/{safe_cam}/start/{after}/end/{before}"),
        _safe_get(f"/api/preview/{safe_cam}/start/{frame_after}/end/{before}/frames"),
        _safe_get("/api/review/activity/motion", {"before": before, "after": after, "scale": 15, "cameras": safe_cam}),
        _safe_get("/api/review", {"before": before, "after": after, "cameras": safe_cam}),
    )

    previews = []
    if isinstance(raw_previews, list):
        for p in raw_previews:
            src = str(p.get("src") or "")
            fname = src.rsplit("/", 1)[-1] if "/" in src else src
            if not re.fullmatch(r"[A-Za-z0-9._-]+\.mp4", fname):
                continue
            previews.append({
                "start": float(p.get("start") or 0),
                "end": float(p.get("end") or 0),
                "url": f"/api/frigate/{dev_id}/preview/mp4/{safe_cam}/{fname}",
            })
        previews.sort(key=lambda x: x["start"])

    frames = []
    if isinstance(raw_frames, list):
        for fn in raw_frames:
            if not isinstance(fn, str) or not re.fullmatch(r"[A-Za-z0-9._-]+\.(webp|jpg|png)", fn):
                continue
            m = re.search(r"-(\d+(?:\.\d+)?)\.(?:webp|jpg|png)$", fn)
            if not m:
                continue
            frames.append({"ts": float(m.group(1)), "file": fn})
        frames.sort(key=lambda x: x["ts"])

    motion = []
    if isinstance(raw_motion, list):
        for item in raw_motion:
            if isinstance(item, dict) and item.get("start_time") is not None:
                motion.append({"t": int(item["start_time"]), "m": round(float(item.get("motion") or 0), 1)})

    reviews = []
    if isinstance(raw_reviews, list):
        for rv in raw_reviews:
            if isinstance(rv, dict) and rv.get("start_time"):
                reviews.append({
                    "s": float(rv["start_time"]),
                    "e": float(rv.get("end_time") or rv["start_time"] + 15),
                    "sev": rv.get("severity") or "detection",
                })

    return {"previews": previews, "frames": frames, "motion": motion, "reviews": reviews}


@router.get("/frigate/{dev_id}/preview/mp4/{cam}/{filename}")
async def frigate_preview_mp4(dev_id: int, cam: str, filename: str, request: Request):
    """代理 Frigate 按小时预生成的低码率预览 MP4（完整 HTTP 206 Range + 兼容手机无 Cookie 播放器）。"""
    verify_media_auth(request)
    safe_cam = _safe(cam)
    if not re.fullmatch(r"[A-Za-z0-9._-]+\.mp4", filename):
        raise HTTPException(400, "非法预览文件名")
    drv = _frigate(dev_id)
    try:
        gen, status, headers = await drv.stream_media(
            f"/clips/previews/{safe_cam}/{filename}",
            range_header=request.headers.get("range"),
            cache_control="public, max-age=3600",
        )
    except DriverError as e:
        raise HTTPException(502, str(e)) from e
    return StreamingResponse(gen, status_code=status, headers=headers, media_type=headers.get("Content-Type", "video/mp4"))


@router.get("/frigate/{dev_id}/preview/frame/{filename}")
async def frigate_preview_frame(dev_id: int, filename: str, _: str = auth_dep):
    """代理 Frigate 实时预缓存的 WebP 预览单帧（毫秒级响应）。"""
    if not re.fullmatch(r"[A-Za-z0-9._-]+\.(webp|jpg|png)", filename):
        raise HTTPException(400, "非法预览帧名")
    drv = _frigate(dev_id)
    try:
        content, ctype = await drv.fetch_image(f"/api/preview/{filename}/thumbnail.webp")
    except DriverError as e:
        raise HTTPException(502, str(e)) from e
    return Response(content, media_type=ctype, headers={"Cache-Control": "public, max-age=3600"})


@router.get("/frigate/{dev_id}/camera/{cam}/frame/{ts}.jpg")
async def frigate_recording_frame(dev_id: int, cam: str, ts: int, h: int = 480, _: str = auth_dep):
    """兜底单帧提取接口：当某摄像头未开启 Frigate preview 缓存时按时间戳抽帧。"""
    drv = _frigate(dev_id)
    safe_cam = _safe(cam)
    try:
        content, ctype = await drv.fetch_image(f"/api/{safe_cam}/recordings/{ts}/snapshot.jpg", {"height": h})
    except DriverError as e:
        raise HTTPException(502, str(e)) from e
    return Response(content, media_type=ctype, headers={"Cache-Control": "max-age=60"})


async def _serve_frigate_vod(dev_id: int, cam: str, start: int, end: int, asset: str, request: Request):
    safe_cam = _safe(cam)
    if end <= start or end - start > 86400:
        raise HTTPException(400, "VOD 时间区间需在 1 秒至 24 小时之间")
    if not re.fullmatch(r"[A-Za-z0-9._-]+\.(m3u8|mp4|m4s|ts)", asset):
        raise HTTPException(400, "非法 VOD 资源名")
    drv = _frigate(dev_id)
    path = f"/vod/{safe_cam}/start/{start}/end/{end}/{asset}"
    try:
        cache = "public, max-age=3600" if asset.endswith((".m4s", ".mp4", ".ts")) else "no-store"
        gen, status, headers = await drv.stream_media(
            path, range_header=request.headers.get("range"), cache_control=cache,
        )
    except DriverError as e:
        raise HTTPException(502, str(e)) from e
    if asset.endswith(".m3u8"):
        headers["Content-Type"] = "application/vnd.apple.mpegurl"
    elif asset.endswith((".m4s", ".mp4")):
        # 与 Frigate nginx 保持完全一致：fMP4 分片使用 video/mp4，确保手机原生 HLS 播放器正常解码
        headers["Content-Type"] = "video/mp4"
    return StreamingResponse(gen, status_code=status, headers=headers, media_type=headers.get("Content-Type", "video/mp4"))


@router.get("/frigate/{dev_id}/vod/t/{mtoken}/{cam}/start/{start}/end/{end}/{asset:path}")
async def frigate_vod_proxy_tokenized(
    dev_id: int, mtoken: str, cam: str, start: int, end: int, asset: str, request: Request,
):
    """路径带签名令牌的 HLS VOD 代理：子列表与 .m4s 相对路径自动继承令牌，手机原生播放器 0 鉴权问题。"""
    verify_media_auth(request, mtoken=mtoken)
    return await _serve_frigate_vod(dev_id, cam, start, end, asset, request)


@router.get("/frigate/{dev_id}/vod/{cam}/start/{start}/end/{end}/{asset:path}")
async def frigate_vod_proxy(dev_id: int, cam: str, start: int, end: int, asset: str, request: Request):
    """代理 Frigate 原生 HLS VOD 历史回放（兼容 Cookie 或 ?mt= 令牌）。"""
    verify_media_auth(request)
    return await _serve_frigate_vod(dev_id, cam, start, end, asset, request)


@router.get("/frigate/{dev_id}/camera/{cam}/recording.mp4")
async def frigate_recording_clip(dev_id: int, cam: str, start: int, end: int, request: Request):
    """按时间戳区间流式播放 Frigate 历史录像（支持 Range 与 ?mt= 令牌）。"""
    verify_media_auth(request)
    if end <= start or end - start > 3600:
        raise HTTPException(400, "回放时间区间需在 1 秒至 60 分钟之间")
    drv = _frigate(dev_id)
    path = f"/api/{_safe(cam)}/start/{start}/end/{end}/clip.mp4"
    try:
        gen, status, headers = await drv.stream_media(path, range_header=request.headers.get("range"))
    except DriverError as e:
        raise HTTPException(502, str(e)) from e
    return StreamingResponse(gen, status_code=status, headers=headers, media_type=headers.get("Content-Type", "video/mp4"))


def _ws_auth(ws: WebSocket) -> str | None:
    token = ws.cookies.get(COOKIE) or ws.query_params.get("token") or ""
    payload = parse_token(token)
    if not payload:
        return None
    user = db.query_one("SELECT * FROM users WHERE username=?", (payload["u"],))
    if not user or user["password_hash"][-8:] != payload.get("v"):
        return None
    return user["username"]


def _ws_connect_kwargs(url: str, headers: dict[str, str]) -> dict[str, Any]:
    kw: dict[str, Any] = {"open_timeout": 8, "ping_interval": 20, "max_size": None}
    if url.startswith("wss://"):
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        kw["ssl"] = ctx
    sig = inspect.signature(websockets.connect).parameters
    if "additional_headers" in sig:
        kw["additional_headers"] = headers
    else:
        kw["extra_headers"] = headers
    return kw


@router.websocket("/frigate/{dev_id}/webrtc/ws")
async def frigate_webrtc_ws(ws: WebSocket, dev_id: int):
    """代理 Frigate / go2rtc WebRTC 信令 WebSocket（支持实时音视频与双向语音对讲）。"""
    if not _ws_auth(ws):
        await ws.close(code=4401)
        return
    drv = monitor.drivers.get(dev_id)
    src = (ws.query_params.get("src") or "").strip()
    if not isinstance(drv, FrigateDriver) or not src or "/" in src or ".." in src:
        await ws.close(code=4404)
        return

    await ws.accept()
    upstream = None
    last_err = ""
    try:
        await drv.ensure_auth()
        for attempt in range(2):
            for url, headers in drv.webrtc_ws_candidates(src):
                try:
                    upstream = await websockets.connect(url, **_ws_connect_kwargs(url, headers))
                    break
                except Exception as e:  # noqa: BLE001
                    last_err = f"{type(e).__name__}: {e}"
            if upstream:
                break
            if attempt == 0 and drv.username:
                await drv.ensure_auth(force=True)
        if not upstream:
            await ws.send_text(json.dumps({"type": "error", "value": f"无法连接 Frigate WebRTC: {last_err}"}))
            await ws.close(code=1011)
            return

        async def c2u():
            try:
                while True:
                    msg = await ws.receive_text()
                    await upstream.send(msg)
            except (WebSocketDisconnect, Exception):  # noqa: BLE001
                pass

        async def u2c():
            try:
                async for msg in upstream:
                    if isinstance(msg, bytes):
                        await ws.send_bytes(msg)
                    else:
                        await ws.send_text(msg)
            except Exception:  # noqa: BLE001
                pass

        t1 = asyncio.create_task(c2u())
        t2 = asyncio.create_task(u2c())
        _, pending = await asyncio.wait({t1, t2}, return_when=asyncio.FIRST_COMPLETED)
        for t in pending:
            t.cancel()
    finally:
        if upstream:
            try:
                await upstream.close()
            except Exception:  # noqa: BLE001
                pass
        try:
            await ws.close()
        except Exception:  # noqa: BLE001
            pass


@router.post("/frigate/{dev_id}/webrtc")
async def frigate_webrtc_http(dev_id: int, src: str, request: Request, _: str = auth_dep):
    """HTTP SDP 交换兜底接口。"""
    sdp = (await request.body()).decode("utf-8", errors="ignore")
    try:
        answer = await _frigate(dev_id).webrtc_offer_http(_safe(src), sdp)
    except DriverError as e:
        raise HTTPException(502, str(e)) from e
    return Response(answer, media_type="application/sdp")


# ====================== 告警 ======================
class RuleIn(BaseModel):
    name: str
    device_id: int | None = None
    metric: str
    op: str = ">"
    threshold: float = 0
    duration: int = 1
    channel_ids: list[int] = []
    enabled: bool = True


def _rule_out(r: dict) -> dict:
    return {**r, "channel_ids": json.loads(r.get("channel_ids") or "[]"), "enabled": bool(r["enabled"])}


@router.get("/alert-rules")
def list_rules(_: str = admin_dep):
    return [_rule_out(r) for r in db.query("SELECT * FROM alert_rules ORDER BY id")]


def _rule_params(b: RuleIn) -> tuple:
    if b.op not in alerts.OPS:
        raise HTTPException(400, "非法比较符")
    return (b.name, b.device_id, b.metric, b.op, b.threshold, max(1, b.duration),
            json.dumps(b.channel_ids), int(b.enabled))


@router.post("/alert-rules")
def create_rule(body: RuleIn, _: str = admin_dep):
    rid = db.execute("INSERT INTO alert_rules(name, device_id, metric, op, threshold, duration, channel_ids, enabled) "
                     "VALUES(?,?,?,?,?,?,?,?)", _rule_params(body))
    return {"id": rid}


@router.put("/alert-rules/{rid}")
def update_rule(rid: int, body: RuleIn, _: str = admin_dep):
    db.execute("UPDATE alert_rules SET name=?, device_id=?, metric=?, op=?, threshold=?, duration=?, channel_ids=?, "
               "enabled=? WHERE id=?", (*_rule_params(body), rid))
    alerts.reset_rule(rid)
    return {"ok": True}


@router.delete("/alert-rules/{rid}")
def delete_rule(rid: int, _: str = admin_dep):
    db.execute("DELETE FROM alert_rules WHERE id=?", (rid,))
    alerts.reset_rule(rid)
    return {"ok": True}


@router.get("/alert-events")
def alert_events(limit: int = 200, _: str = admin_dep):
    return db.query(
        "SELECT e.*, d.name AS device_name, r.name AS rule_name FROM alert_events e "
        "LEFT JOIN devices d ON d.id=e.device_id LEFT JOIN alert_rules r ON r.id=e.rule_id "
        "ORDER BY e.id DESC LIMIT ?", (min(limit, 1000),))


@router.get("/alerts/active")
def active_alerts(_: str = auth_dep):
    out = []
    for rid, did in alerts.firing_list():
        ev = db.query_one("SELECT * FROM alert_events WHERE rule_id=? AND device_id=? ORDER BY id DESC LIMIT 1",
                          (rid, did))
        if ev:
            out.append(ev)
    return out


# ====================== 通知渠道 ======================
class ChannelIn(BaseModel):
    name: str
    type: str
    config: dict[str, Any] = {}
    enabled: bool = True


@router.get("/channels")
def list_channels(_: str = admin_dep):
    rows = db.query("SELECT * FROM channels ORDER BY id")
    return [{**r, "config": json.loads(decrypt(r["config"]) or "{}"), "enabled": bool(r["enabled"])} for r in rows]


@router.post("/channels")
def create_channel(body: ChannelIn, _: str = admin_dep):
    if body.type not in CHANNEL_TYPES:
        raise HTTPException(400, "未知渠道类型")
    cid = db.execute("INSERT INTO channels(name, type, config, enabled) VALUES(?,?,?,?)",
                     (body.name, body.type, encrypt(json.dumps(body.config)), int(body.enabled)))
    return {"id": cid}


@router.put("/channels/{cid}")
def update_channel(cid: int, body: ChannelIn, _: str = admin_dep):
    db.execute("UPDATE channels SET name=?, type=?, config=?, enabled=? WHERE id=?",
               (body.name, body.type, encrypt(json.dumps(body.config)), int(body.enabled), cid))
    return {"ok": True}


@router.delete("/channels/{cid}")
def delete_channel(cid: int, _: str = admin_dep):
    db.execute("DELETE FROM channels WHERE id=?", (cid,))
    return {"ok": True}


@router.post("/channels/test")
async def test_channel(body: ChannelIn, _: str = admin_dep):
    try:
        await send(body.type, body.config, "HomeWatch 测试通知", "如果你收到这条消息，说明通知渠道配置正确。", "info")
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)}
    return {"ok": True}


# ====================== 内置 WireGuard 远程安全访问 ======================
class WgConfigIn(BaseModel):
    enabled: bool | None = None
    endpoint: str | None = None
    listen_port: int | None = None
    address: str | None = None
    allowed_ips: str | None = None
    dns: str | None = None
    home_url: str | None = None
    lan_url: str | None = None


class WgPeerIn(BaseModel):
    name: str = ""


@router.get("/wg/status")
def wg_status(_: str = admin_dep):
    return wireguard.get_status()


@router.put("/wg/config")
def wg_update_config(body: WgConfigIn, _: str = admin_dep):
    return wireguard.update_config(body.model_dump(exclude_none=True))


@router.post("/wg/peers")
def wg_create_peer(body: WgPeerIn, _: str = admin_dep):
    try:
        return wireguard.create_peer(body.name)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@router.get("/wg/peers/{peer_id}/export")
def wg_export_peer(peer_id: str, _: str = admin_dep):
    res = wireguard.export_peer(peer_id)
    if not res:
        raise HTTPException(404, "设备不存在")
    return res


@router.delete("/wg/peers/{peer_id}")
def wg_delete_peer(peer_id: str, _: str = admin_dep):
    if not wireguard.delete_peer(peer_id):
        raise HTTPException(404, "设备不存在")
    return {"ok": True}
