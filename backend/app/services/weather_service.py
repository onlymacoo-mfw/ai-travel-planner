"""Weather forecast via Open-Meteo (default) or Amap Weather (optional key)."""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Any

import httpx

from ..db import now_iso
from ..net import URLNotAllowed, safe_request
from . import settings_service

logger = logging.getLogger(__name__)

WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]

WMO_MAP: dict[int, tuple[str, str]] = {
    0: ("晴", "sun"),
    1: ("晴间多云", "sun-cloud"),
    2: ("多云", "cloud"),
    3: ("阴", "cloud"),
    45: ("雾", "fog"),
    48: ("雾凇", "fog"),
    51: ("小毛毛雨", "rain"),
    53: ("毛毛雨", "rain"),
    55: ("较强毛毛雨", "rain"),
    56: ("冻毛毛雨", "rain"),
    57: ("强冻毛毛雨", "rain"),
    61: ("小雨", "rain"),
    63: ("中雨", "rain"),
    65: ("大雨", "rain"),
    66: ("冻雨", "rain"),
    67: ("强冻雨", "rain"),
    71: ("小雪", "snow"),
    73: ("中雪", "snow"),
    75: ("大雪", "snow"),
    77: ("米雪", "snow"),
    80: ("阵雨", "rain"),
    81: ("较强阵雨", "rain"),
    82: ("强阵雨", "rain"),
    85: ("阵雪", "snow"),
    86: ("强阵雪", "snow"),
    95: ("雷阵雨", "storm"),
    96: ("雷阵雨伴冰雹", "storm"),
    99: ("强雷暴伴冰雹", "storm"),
}


class WeatherError(RuntimeError):
    pass


def describe_weather(code: int) -> tuple[str, str]:
    return WMO_MAP.get(code, ("未知天气", "cloud"))


def judge_alert(text: str, tmax: float | None, tmin: float | None, precip: float | None, wind: float | None) -> list[dict[str, str]]:
    alerts: list[dict[str, str]] = []
    if (precip is not None and precip >= 60) or any(k in text for k in ("雨", "雪", "雷", "冰雹")):
        level = "warning" if (precip is not None and precip >= 60) or "雷" in text or "大雪" in text else "notice"
        alerts.append({"type": "rain", "level": level, "message": "有降水可能，优先安排室内场馆，带好雨具并预留交通时间。"})
    if tmax is not None and tmax >= 35:
        alerts.append({"type": "heat", "level": "warning", "message": "高温天气，避开 11:00-15:00 户外暴走，多补水，优先室内景点。"})
    if tmin is not None and tmin <= -5:
        alerts.append({"type": "cold", "level": "warning", "message": "严寒天气，注意防寒保暖，减少清晨与夜间长时间户外停留。"})
    if wind is not None and wind >= 38:
        alerts.append({"type": "wind", "level": "warning", "message": "风力较大，谨慎安排游船、登高与临水项目。"})
    if "雾" in text or "霾" in text:
        alerts.append({"type": "visibility", "level": "notice", "message": "能见度可能受影响，观景台与夜景体验或打折扣，可改为室内博物馆。"})
    return alerts


def build_advice(weather_text: str, tmax: float | None, tmin: float | None) -> str:
    parts: list[str] = []
    if "雨" in weather_text or "雷" in weather_text:
        parts.append("带伞，优先室内备选")
    elif "雪" in weather_text:
        parts.append("防滑保暖，预留交通时间")
    elif "晴" in weather_text:
        parts.append("适合户外，注意防晒")
    else:
        parts.append("适合城市漫步，出门前再看实时预报")
    if tmax is not None and tmax >= 33:
        parts.append("午后高温，避开暴晒")
    if tmin is not None and tmin <= 0:
        parts.append("早晚寒冷，穿厚外套")
    return "；".join(parts)


def summarize_alerts(days: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for day in days:
        for alert in day.get("alerts", []):
            out.append({"date": day["date"], **alert})
    return out


async def _open_meteo(ctx: Any, lat: float, lon: float) -> list[dict[str, Any]]:
    url = "https://api.open-meteo.com/v1/forecast"
    params = {
        "latitude": f"{lat:.4f}",
        "longitude": f"{lon:.4f}",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,wind_speed_10m_max",
        "timezone": "auto",
        "forecast_days": 16,
    }
    try:
        resp = await safe_request(ctx, "GET", url, params=params, timeout=18, max_bytes=1_000_000)
    except URLNotAllowed as exc:
        raise WeatherError(f"天气请求被安全策略拦截：{exc}") from exc
    except httpx.TimeoutException as exc:
        raise WeatherError("天气服务请求超时，请稍后重试") from exc
    except httpx.HTTPError as exc:
        raise WeatherError(f"天气服务网络错误：{type(exc).__name__}") from exc
    if resp.status_code >= 400:
        raise WeatherError(f"天气服务返回 HTTP {resp.status_code}")
    try:
        data = resp.json()
        daily = data["daily"]
        times = daily["time"]
        codes = daily.get("weather_code", [])
        tmaxs = daily.get("temperature_2m_max", [])
        tmins = daily.get("temperature_2m_min", [])
        precips = daily.get("precipitation_probability_max", [])
        winds = daily.get("wind_speed_10m_max", [])
    except (ValueError, KeyError, TypeError) as exc:
        raise WeatherError("天气数据格式异常") from exc
    days: list[dict[str, Any]] = []
    for idx, day_str in enumerate(times):
        code = int(codes[idx]) if idx < len(codes) and codes[idx] is not None else -1
        text, icon = describe_weather(code)
        tmax = float(tmaxs[idx]) if idx < len(tmaxs) and tmaxs[idx] is not None else None
        tmin = float(tmins[idx]) if idx < len(tmins) and tmins[idx] is not None else None
        precip = float(precips[idx]) if idx < len(precips) and precips[idx] is not None else None
        wind = float(winds[idx]) if idx < len(winds) and winds[idx] is not None else None
        d = date.fromisoformat(day_str)
        days.append({
            "date": day_str,
            "weekday": WEEKDAYS[d.weekday()],
            "weather_code": code,
            "weather": text,
            "icon": icon,
            "temp_max": tmax,
            "temp_min": tmin,
            "precipitation_probability": precip,
            "wind_speed_max": wind,
            "alerts": judge_alert(text, tmax, tmin, precip, wind),
            "advice": build_advice(text, tmax, tmin),
            "source": "open-meteo",
        })
    return days


async def _amap(ctx: Any, city: str, key: str) -> list[dict[str, Any]]:
    resp = await safe_request(
        ctx, "GET", "https://restapi.amap.com/v3/weather/weatherInfo",
        params={"key": key, "city": city, "extensions": "all"},
        timeout=15, max_bytes=1_000_000,
    )
    if resp.status_code >= 400:
        raise WeatherError(f"高德天气返回 HTTP {resp.status_code}")
    data = resp.json()
    if str(data.get("status")) != "1":
        raise WeatherError(f"高德天气调用失败：{data.get('info', '未知错误')}")
    forecasts = data.get("forecasts") or []
    if not forecasts:
        raise WeatherError("高德天气未返回预报数据（可能仅支持查询未来几天）")
    casts = forecasts[0].get("casts") or []
    days: list[dict[str, Any]] = []
    for cast in casts:
        day_text = cast.get("dayweather", "")
        night_text = cast.get("nightweather", "")
        text = day_text if day_text == night_text or not night_text else f"{day_text}转{night_text}"
        try:
            d = date.fromisoformat(cast["date"])
            weekday = WEEKDAYS[d.weekday()]
        except (KeyError, ValueError):
            weekday = ""
        tmax = float(cast["daytemp"]) if cast.get("daytemp") not in (None, "") else None
        tmin = float(cast["nighttemp"]) if cast.get("nighttemp") not in (None, "") else None
        icon = "rain" if "雨" in text else "snow" if "雪" in text else "sun" if "晴" in text else "cloud"
        days.append({
            "date": cast.get("date", ""),
            "weekday": weekday,
            "weather_code": None,
            "weather": text,
            "icon": icon,
            "temp_max": tmax,
            "temp_min": tmin,
            "precipitation_probability": None,
            "wind_speed_max": None,
            "alerts": judge_alert(text, tmax, tmin, None, None),
            "advice": build_advice(text, tmax, tmin),
            "source": "amap",
        })
    return days


async def get_forecast(ctx: Any, *, city: str, lat: float | None, lon: float | None, start_date: str | None, days: int = 7, best_season: str = "") -> dict[str, Any]:
    today = date.today()
    try:
        start = date.fromisoformat(start_date) if start_date else today
    except ValueError:
        start = today
    end = start + timedelta(days=max(1, min(days, 16)) - 1)
    horizon = today + timedelta(days=15)

    provider = settings_service.load_raw(ctx).get("weather", {}).get("provider", "open-meteo")
    warnings: list[str] = []
    used_provider = "open-meteo"
    all_days: list[dict[str, Any]] = []
    forecast_available = False

    if provider == "amap":
        key = settings_service.get_weather_amap_key(ctx)
        if key:
            try:
                all_days = await _amap(ctx, city, key)
                used_provider = "amap"
                forecast_available = bool(all_days)
            except (WeatherError, URLNotAllowed, httpx.HTTPError, ValueError) as exc:
                warnings.append(f"高德天气不可用（{exc}），已回退 Open-Meteo。")
        else:
            warnings.append("已选择高德天气但未配置 Key，本次使用 Open-Meteo。")

    if used_provider == "open-meteo" and start <= horizon:
        if lat is None or lon is None:
            geo = await geocode_city(ctx, city)
            if not geo:
                raise WeatherError("无法获取目的地坐标，暂不能查询天气")
            lat, lon = geo["lat"], geo["lon"]
        try:
            all_days = await _open_meteo(ctx, lat, lon)
            forecast_available = True
        except WeatherError as exc:
            if not warnings:
                raise
            warnings.append(f"Open-Meteo 回退也失败：{exc}")

    selected = [d for d in all_days if start.isoformat() <= d["date"] <= end.isoformat()]
    notes: list[str] = []
    if not selected:
        notes.append("所选日期暂无逐日预报（Open-Meteo 通常提供未来 15 天）。请出发前 7 天再次查询。")
    elif end > horizon:
        notes.append("部分日期超出现有预报范围，仅展示已覆盖日期。")
    if best_season:
        notes.append(f"季节参考：{best_season}")

    return {
        "city": city,
        "provider": used_provider,
        "source": "高德开放平台天气 API" if used_provider == "amap" else "Open-Meteo 天气预报 API",
        "fetched_at": now_iso(),
        "forecast_available": bool(selected),
        "requested_start": start.isoformat(),
        "requested_end": end.isoformat(),
        "days": selected,
        "alerts": summarize_alerts(selected),
        "notes": notes,
        "warnings": warnings,
    }


async def geocode_city(ctx: Any, name: str) -> dict[str, Any] | None:
    try:
        resp = await safe_request(
            ctx, "GET", "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": name, "count": 1, "language": "zh", "format": "json"},
            timeout=15, max_bytes=500_000,
        )
    except (URLNotAllowed, httpx.HTTPError):
        return None
    if resp.status_code >= 400:
        return None
    try:
        data = resp.json()
    except ValueError:
        return None
    results = data.get("results") or []
    if not results:
        return None
    item = results[0]
    return {
        "name": name,
        "lat": float(item["latitude"]),
        "lon": float(item["longitude"]),
        "country": item.get("country", ""),
        "admin1": item.get("admin1", ""),
        "timezone": item.get("timezone", ""),
    }
