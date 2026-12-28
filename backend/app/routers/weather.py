from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from ..deps import get_ctx, get_current_user
from ..services import destination_service, weather_service

router = APIRouter(prefix="/api", tags=["天气"])


@router.get("/weather")
async def get_weather(
    destination_id: int | None = Query(default=None),
    city: str | None = Query(default=None),
    lat: float | None = Query(default=None),
    lon: float | None = Query(default=None),
    start_date: str | None = Query(default=None),
    days: int = Query(default=3, ge=1, le=16),
    _: dict[str, Any] = Depends(get_current_user),
    ctx: Any = Depends(get_ctx),
) -> dict[str, Any]:
    best_season = ""
    if destination_id is not None:
        bundle = destination_service.get_bundle(ctx, destination_id)
        if not bundle:
            raise HTTPException(status_code=404, detail={"code": "not_found", "message": "目的地不存在"})
        dest = bundle["destination"]
        city = dest["name"]
        lat, lon = dest.get("lat"), dest.get("lon")
        best_season = dest.get("best_season", "")
    if not city and lat is None:
        raise HTTPException(status_code=422, detail={"code": "validation_error", "message": "需要 destination_id、city 或经纬度"})
    return await weather_service.get_forecast(ctx, city=city or "目的地", lat=lat, lon=lon, start_date=start_date, days=days, best_season=best_season)
