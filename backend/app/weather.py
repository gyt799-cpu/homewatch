"""内置城市天气服务：输入任意中文/英文城市名（含县/区/旗）即可获取实时天气与 4 日预报。

数据源：
1. 地理编码：Open-Meteo Geocoding（优先，极速）→ OpenStreetMap Nominatim（兜底，完整支持中国县/区/旗如「乌审旗」）
2. 天气预报：Open-Meteo Forecast API（免费免 Key，全球与国内访问稳定）
"""
from __future__ import annotations

import time
from typing import Any

import httpx

from . import db

CACHE_TTL = 900  # 15 分钟缓存
_cache: dict[str, tuple[float, dict[str, Any]]] = {}

# WMO 天气代码 -> (中文描述, 图标分类)
WMO_MAP: dict[int, tuple[str, str]] = {
    0: ("晴", "sun"),
    1: ("大部晴朗", "sun"),
    2: ("多云", "cloud"),
    3: ("阴", "cloud"),
    45: ("雾", "fog"),
    48: ("冻雾", "fog"),
    51: ("毛毛雨", "rain"),
    53: ("小雨", "rain"),
    55: ("中雨", "rain"),
    56: ("冻毛毛雨", "rain"),
    57: ("冻雨", "rain"),
    61: ("小雨", "rain"),
    63: ("中雨", "rain"),
    65: ("大雨", "rain"),
    66: ("小冻雨", "rain"),
    67: ("大冻雨", "rain"),
    71: ("小雪", "snow"),
    73: ("中雪", "snow"),
    75: ("大雪", "snow"),
    77: ("雪粒", "snow"),
    80: ("小阵雨", "rain"),
    81: ("阵雨", "rain"),
    82: ("强阵雨", "rain"),
    85: ("小阵雪", "snow"),
    86: ("大阵雪", "snow"),
    95: ("雷阵雨", "storm"),
    96: ("雷雨伴冰雹", "storm"),
    99: ("强雷暴冰雹", "storm"),
}


def _wmo(code: Any) -> tuple[str, str]:
    try:
        c = int(code)
    except (TypeError, ValueError):
        return ("未知", "cloud")
    return WMO_MAP.get(c, ("多云", "cloud"))


class WeatherError(RuntimeError):
    pass


async def geocode(city: str) -> dict[str, Any]:
    """将城市名解析为经纬度（支持国内地级市、县、区、旗）。"""
    q = city.strip()
    if not q:
        raise WeatherError("请输入城市名称")

    # 允许直接输入 "纬度,经度"
    if "," in q:
        parts = [p.strip() for p in q.split(",", 1)]
        try:
            lat, lon = float(parts[0]), float(parts[1])
            return {"name": q, "region": "", "lat": lat, "lon": lon}
        except ValueError:
            pass

    async with httpx.AsyncClient(timeout=httpx.Timeout(8.0), follow_redirects=True) as client:
        # 1) 优先 Open-Meteo Geocoding
        try:
            r = await client.get(
                "https://geocoding-api.open-meteo.com/v1/search",
                params={"name": q, "count": 1, "language": "zh", "format": "json"},
            )
            if r.status_code == 200:
                res = (r.json().get("results") or [None])[0]
                if res:
                    region = " · ".join(x for x in [res.get("admin1"), res.get("country")] if x and x != res.get("name"))
                    return {
                        "name": res.get("name") or q,
                        "region": region,
                        "lat": float(res["latitude"]),
                        "lon": float(res["longitude"]),
                    }
        except httpx.HTTPError:
            pass

        # 2) 兜底 OpenStreetMap Nominatim（完整支持县/区/旗，如「乌审旗」）
        try:
            r = await client.get(
                "https://nominatim.openstreetmap.org/search",
                params={"q": q, "format": "json", "limit": 1, "accept-language": "zh-CN"},
                headers={"User-Agent": "HomeWatch/1.0 (+https://github.com/homewatch)"},
            )
            if r.status_code == 200:
                arr = r.json()
                if isinstance(arr, list) and arr:
                    hit = arr[0]
                    disp = str(hit.get("display_name") or "")
                    short_name = hit.get("name") or q
                    return {
                        "name": short_name,
                        "region": disp,
                        "lat": float(hit["lat"]),
                        "lon": float(hit["lon"]),
                    }
        except httpx.HTTPError as e:
            raise WeatherError(f"城市解析网络失败: {e or type(e).__name__}") from e

    raise WeatherError(f"未找到城市「{q}」，请检查名称（如：北京、上海、乌审旗）")


async def fetch_weather(city: str, force: bool = False, geo: dict[str, Any] | None = None) -> dict[str, Any]:
    """获取城市实时天气及 4 日预报（默认缓存 15 分钟）。"""
    q = city.strip()
    if not q:
        return {"enabled": False, "city": ""}

    now = time.time()
    cached = _cache.get(q)
    if not force and cached and now - cached[0] < CACHE_TTL:
        return cached[1]

    if not geo or geo.get("lat") is None or geo.get("lon") is None:
        # 检查数据库里是否已缓存该城市的经纬度
        saved_geo = db.get_setting("weather_geo")
        if isinstance(saved_geo, dict) and saved_geo.get("query") == q and saved_geo.get("lat") is not None:
            geo = saved_geo
        else:
            geo = await geocode(q)

    lat, lon = geo["lat"], geo["lon"]
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(8.0), follow_redirects=True) as client:
            r = await client.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": lat,
                    "longitude": lon,
                    "current": "temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m",
                    "daily": "weather_code,temperature_2m_max,temperature_2m_min",
                    "timezone": "auto",
                    "forecast_days": 4,
                },
            )
            r.raise_for_status()
            data = r.json()
    except httpx.HTTPError as e:
        # 网络波动时如有旧缓存则降级返回旧缓存
        if cached:
            return cached[1]
        raise WeatherError(f"获取天气失败: {e or type(e).__name__}") from e

    cur = data.get("current") or {}
    text, icon = _wmo(cur.get("weather_code"))
    daily_raw = data.get("daily") or {}
    dates = daily_raw.get("time") or []
    codes = daily_raw.get("weather_code") or []
    tmaxs = daily_raw.get("temperature_2m_max") or []
    tmins = daily_raw.get("temperature_2m_min") or []

    daily = []
    for i, d_str in enumerate(dates[:4]):
        dt, di = _wmo(codes[i] if i < len(codes) else 0)
        daily.append({
            "date": d_str,
            "text": dt,
            "icon": di,
            "max": round(float(tmaxs[i]), 1) if i < len(tmaxs) and tmaxs[i] is not None else None,
            "min": round(float(tmins[i]), 1) if i < len(tmins) and tmins[i] is not None else None,
        })

    result = {
        "enabled": True,
        "city": q,
        "name": geo.get("name") or q,
        "region": geo.get("region") or "",
        "lat": lat,
        "lon": lon,
        "temp": round(float(cur["temperature_2m"]), 1) if cur.get("temperature_2m") is not None else None,
        "feels_like": round(float(cur["apparent_temperature"]), 1) if cur.get("apparent_temperature") is not None else None,
        "humidity": int(round(float(cur["relative_humidity_2m"]))) if cur.get("relative_humidity_2m") is not None else None,
        "wind_kmh": round(float(cur["wind_speed_10m"]), 1) if cur.get("wind_speed_10m") is not None else None,
        "text": text,
        "icon": icon,
        "today_min": daily[0]["min"] if daily else None,
        "today_max": daily[0]["max"] if daily else None,
        "daily": daily,
        "updated_at": int(now),
    }
    _cache[q] = (now, result)
    return result
