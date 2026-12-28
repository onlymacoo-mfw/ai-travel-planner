from __future__ import annotations

import math
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query

from ..deps import get_ctx, get_current_user
from ..services import maps_service, settings_service, weather_service

router = APIRouter(prefix="/api/maps", tags=["地图与路线"])


@router.get("/config")
def map_config(_: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    cfg = settings_service.get_map_config(ctx)
    return {
        "provider": cfg.get("provider", "osm"),
        "tile_url": cfg.get("tile_url", "https://tile.openstreetmap.de/{z}/{x}/{y}.png"),
        "attribution": "© OpenStreetMap contributors",
        "has_amap_web_key": bool(cfg.get("amap_web_key")),
    }


@router.post("/route")
async def plan_route(payload: dict[str, Any] = Body(...), _: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    raw_points = payload.get("points")
    if not isinstance(raw_points, list) or len(raw_points) < 2:
        raise HTTPException(status_code=422, detail={"code": "validation_error", "message": "至少需要两个路线点"})
    if len(raw_points) > 25:
        raise HTTPException(status_code=422, detail={"code": "validation_error", "message": "单次路线规划最多支持 25 个点"})
    points = []
    for p in raw_points:
        if not isinstance(p, dict):
            raise HTTPException(status_code=422, detail={"code": "validation_error", "message": "路线点格式不正确"})
        try:
            lat, lon = float(p.get("lat")), float(p.get("lon"))
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail={"code": "validation_error", "message": "路线点缺少经纬度"})
        if not (math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180):
            raise HTTPException(status_code=422, detail={"code": "validation_error", "message": "经纬度超出合法范围"})
        points.append({"lat": lat, "lon": lon, "name": str(p.get("name") or p.get("title") or "")[:60]})
    mode = str(payload.get("mode") or "public_transit")
    city = str(payload.get("city") or "")
    return await maps_service.get_route(ctx, points, mode=mode, city=city)


@router.get("/geocode")
async def geocode(q: str = Query(min_length=1, max_length=40), _: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    result = await weather_service.geocode_city(ctx, q)
    if not result:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "未找到该地点"})
    return result
