"""Map routing adapters: OSRM (walking / cycling / driving) and Amap transit."""
from __future__ import annotations

import logging
import math
from typing import Any

import httpx

from ..net import URLNotAllowed, safe_request
from . import settings_service

logger = logging.getLogger(__name__)

MODE_LABELS = {
    "walking": "步行",
    "public_transit": "公交/地铁",
    "driving": "自驾",
    "rideshare": "打车",
    "bicycle": "骑行",
    "mixed": "智能混搭",
}

ESTIMATE_SPEED_KMH = {
    "walking": 4.5,
    "bicycle": 12.0,
    "driving": 28.0,
    "rideshare": 30.0,
    "public_transit": 18.0,
    "mixed": 16.0,
}
ROAD_FACTOR = {
    "walking": 1.25,
    "bicycle": 1.25,
    "driving": 1.35,
    "rideshare": 1.35,
    "public_transit": 1.4,
    "mixed": 1.35,
}


class RouteError(RuntimeError):
    pass


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * radius * math.asin(min(1.0, math.sqrt(a)))


def estimate_leg(mode: str, a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    mode = mode if mode in ESTIMATE_SPEED_KMH else "public_transit"
    straight = haversine_km(float(a["lat"]), float(a["lon"]), float(b["lat"]), float(b["lon"]))
    distance = straight * ROAD_FACTOR[mode]
    minutes = distance / ESTIMATE_SPEED_KMH[mode] * 60
    if mode == "public_transit":
        minutes += 8  # 候车与进出站
    elif mode in ("driving", "rideshare"):
        minutes += 3
    elif mode == "mixed":
        minutes += 5
    note = "按直线距离与道路系数估算，实际以地图导航为准"
    if mode == "public_transit":
        note = "未配置高德公交规划时按里程与候车时间估算，实际以地图 App 为准"
    return {
        "mode": mode,
        "mode_label": MODE_LABELS.get(mode, mode),
        "distance_km": round(distance, 2),
        "duration_min": max(2, int(math.ceil(minutes))),
        "source": "estimate",
        "note": note,
    }


def _format_coords(points: list[dict[str, Any]]) -> str:
    return ";".join(f"{float(p['lon']):.6f},{float(p['lat']):.6f}" for p in points)


async def _osrm_route(ctx: Any, points: list[dict[str, Any]], mode: str) -> dict[str, Any]:
    coords = _format_coords(points)
    if mode == "walking":
        url = f"https://routing.openstreetmap.de/routed-foot/route/v1/foot/{coords}"
    elif mode == "bicycle":
        url = f"https://routing.openstreetmap.de/routed-foot/route/v1/bike/{coords}"
    else:
        url = f"https://router.project-osrm.org/route/v1/driving/{coords}"
    resp = await safe_request(
        ctx, "GET", url,
        params={"overview": "full", "geometries": "geojson", "steps": "false", "alternatives": "false"},
        timeout=20, max_bytes=2_000_000,
    )
    if resp.status_code >= 400:
        raise RouteError(f"OSRM 路径规划返回 HTTP {resp.status_code}")
    data = resp.json()
    if data.get("code") != "Ok" or not data.get("routes"):
        raise RouteError(f"OSRM 未能规划路线：{data.get('message') or data.get('code')}")
    route = data["routes"][0]
    legs_out = []
    for idx, leg in enumerate(route.get("legs", [])):
        legs_out.append({
            "from_index": idx,
            "to_index": idx + 1,
            "mode": mode,
            "mode_label": MODE_LABELS.get(mode, mode),
            "distance_km": round(float(leg.get("distance", 0)) / 1000, 2),
            "duration_min": max(1, int(round(float(leg.get("duration", 0)) / 60))),
            "source": "osrm",
            "note": "OpenStreetMap / OSRM 实时路径规划（不含实时路况）",
        })
    geometry = []
    geom = route.get("geometry") or {}
    if geom.get("type") == "LineString" and isinstance(geom.get("coordinates"), list):
        geometry = geom["coordinates"]
    if not geometry:
        geometry = [[float(p["lon"]), float(p["lat"])] for p in points]
    return {
        "mode": mode,
        "mode_label": MODE_LABELS.get(mode, mode),
        "source": "osrm",
        "source_label": "OSRM 开源路径规划（OpenStreetMap 数据）",
        "distance_km": round(float(route.get("distance", 0)) / 1000, 2),
        "duration_min": max(1, int(round(float(route.get("duration", 0)) / 60))),
        "geometry": geometry,
        "legs": legs_out,
        "warning": None,
    }


def _wgs84_to_gcj02(lat: float, lon: float) -> tuple[float, float]:
    """Convert WGS84 to GCJ-02 for Amap API compatibility."""
    a = 6378245.0
    ee = 0.00669342162296594323

    def transform_lat(x: float, y: float) -> float:
        ret = -100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * math.sqrt(abs(x))
        ret += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
        ret += (20.0 * math.sin(y * math.pi) + 40.0 * math.sin(y / 3.0 * math.pi)) * 2.0 / 3.0
        ret += (160.0 * math.sin(y / 12.0 * math.pi) + 320 * math.sin(y * math.pi / 30.0)) * 2.0 / 3.0
        return ret

    def transform_lon(x: float, y: float) -> float:
        ret = 300.0 + x + 2.0 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * math.sqrt(abs(x))
        ret += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
        ret += (20.0 * math.sin(x * math.pi) + 40.0 * math.sin(x / 3.0 * math.pi)) * 2.0 / 3.0
        ret += (150.0 * math.sin(x / 12.0 * math.pi) + 300.0 * math.sin(x / 30.0 * math.pi)) * 2.0 / 3.0
        return ret

    dlat = transform_lat(lon - 105.0, lat - 35.0)
    dlon = transform_lon(lon - 105.0, lat - 35.0)
    rad_lat = lat / 180.0 * math.pi
    magic = math.sin(rad_lat)
    magic = 1 - ee * magic * magic
    sqrt_magic = math.sqrt(magic)
    dlat = (dlat * 180.0) / ((a * (1 - ee)) / (magic * sqrt_magic) * math.pi)
    dlon = (dlon * 180.0) / (a / sqrt_magic * math.cos(rad_lat) * math.pi)
    return lat + dlat, lon + dlon


async def _amap_transit(ctx: Any, points: list[dict[str, Any]], key: str, city: str) -> dict[str, Any]:
    legs_out = []
    total_distance = 0.0
    total_duration = 0
    for idx in range(len(points) - 1):
        a, b = points[idx], points[idx + 1]
        a_lat, a_lon = _wgs84_to_gcj02(float(a["lat"]), float(a["lon"]))
        b_lat, b_lon = _wgs84_to_gcj02(float(b["lat"]), float(b["lon"]))
        resp = await safe_request(
            ctx, "GET", "https://restapi.amap.com/v3/direction/transit/integrated",
            params={
                "key": key, "origin": f"{a_lon:.6f},{a_lat:.6f}", "destination": f"{b_lon:.6f},{b_lat:.6f}",
                "city": city, "cityd": city, "strategy": "0",
            },
            timeout=20, max_bytes=2_000_000,
        )
        if resp.status_code >= 400:
            raise RouteError(f"高德公交规划返回 HTTP {resp.status_code}")
        data = resp.json()
        if str(data.get("status")) != "1":
            raise RouteError(f"高德公交规划失败：{data.get('info', '未知错误')}")
        route = data.get("route") or {}
        transits = route.get("transits") or []
        if not transits:
            raise RouteError("高德未返回公交方案")
        best = min(transits, key=lambda t: int(t.get("duration") or 999999))
        dist = round(float(best.get("distance") or 0) / 1000, 2)
        dur = max(1, int(round(float(best.get("duration") or 0) / 60)))
        total_distance += dist
        total_duration += dur
        legs_out.append({
            "from_index": idx, "to_index": idx + 1, "mode": "public_transit", "mode_label": "公交/地铁",
            "distance_km": dist, "duration_min": dur, "source": "amap",
            "note": "高德地图公交/地铁规划（不含实时拥堵与班次等待）",
        })
    return {
        "mode": "public_transit", "mode_label": MODE_LABELS["public_transit"],
        "source": "amap", "source_label": "高德地图公交规划 API",
        "distance_km": round(total_distance, 2), "duration_min": total_duration,
        "geometry": [[float(p["lon"]), float(p["lat"])] for p in points],
        "legs": legs_out, "warning": "高德未返回折线坐标，地图上连线为站点间示意。",
    }


def _estimate_route(points: list[dict[str, Any]], mode: str) -> dict[str, Any]:
    legs = []
    for idx in range(len(points) - 1):
        leg = estimate_leg(mode, points[idx], points[idx + 1])
        leg.update({"from_index": idx, "to_index": idx + 1})
        legs.append(leg)
    return {
        "mode": mode, "mode_label": MODE_LABELS.get(mode, mode),
        "source": "estimate", "source_label": "离线估算（非地图 API）",
        "distance_km": round(sum(l["distance_km"] for l in legs), 2),
        "duration_min": sum(l["duration_min"] for l in legs),
        "geometry": [[float(p["lon"]), float(p["lat"])] for p in points],
        "legs": legs,
        "warning": "当前结果为按里程与速度估算，仅供参考；实际路线请以地图导航为准。",
    }


async def get_route(ctx: Any, points: list[dict[str, Any]], mode: str = "public_transit", city: str = "") -> dict[str, Any]:
    if len(points) < 2:
        raise RouteError("至少需要两个坐标点")
    if len(points) > 25:
        raise RouteError("单次路线规划最多支持 25 个坐标点")
    mode = mode if mode in MODE_LABELS else "public_transit"
    target_mode = "public_transit" if mode == "mixed" else mode

    if target_mode == "public_transit":
        key = settings_service.get_map_config(ctx).get("amap_web_key")
        if key:
            try:
                return await _amap_transit(ctx, points, key, city or "全国")
            except (RouteError, URLNotAllowed, httpx.HTTPError, ValueError) as exc:
                logger.warning("Amap transit failed: %s", exc)
                fallback = _estimate_route(points, mode)
                fallback["warning"] = f"高德公交规划不可用（{exc}），已回退为离线估算。"
                return fallback
        return _estimate_route(points, mode)

    if target_mode == "rideshare":
        # Rideshare uses road routing; display label remains 打车.
        try:
            result = await _osrm_route(ctx, points, "driving")
            result["mode"] = "rideshare"
            result["mode_label"] = MODE_LABELS["rideshare"]
            for leg in result["legs"]:
                leg["mode"] = "rideshare"
                leg["mode_label"] = MODE_LABELS["rideshare"]
                leg["note"] = "按驾车路线估算，未含网约车等待与动态溢价"
            return result
        except (RouteError, URLNotAllowed, httpx.HTTPError, ValueError) as exc:
            logger.warning("OSRM road route failed: %s", exc)
            fallback = _estimate_route(points, "rideshare")
            fallback["warning"] = f"路径服务不可用（{exc}），已回退为离线估算。"
            return fallback

    try:
        return await _osrm_route(ctx, points, target_mode)
    except (RouteError, URLNotAllowed, httpx.HTTPError, ValueError) as exc:
        logger.warning("OSRM route failed: %s", exc)
        fallback = _estimate_route(points, target_mode)
        fallback["warning"] = f"路径服务不可用（{exc}），已回退为离线估算。"
        return fallback
