"""Hiking topic API: nationwide built-in routes with offline geometry and recommendations."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from ..deps import get_ctx, get_current_user
from ..services import hiking_service

router = APIRouter(prefix="/api/hiking", tags=["徒步专题"])


@router.get("/routes")
def list_routes(
    q: str = Query(default="", max_length=60),
    region: str = Query(default="", max_length=20),
    province: str = Query(default="", max_length=20),
    difficulty: str = Query(default="", max_length=20),
    sort: str = Query(default="rating", max_length=20),
    limit: int = Query(default=60, ge=1, le=100),
    _: dict[str, Any] = Depends(get_current_user),
    ctx: Any = Depends(get_ctx),
) -> dict[str, Any]:
    return hiking_service.list_routes(ctx, q=q, region=region, province=province, difficulty=difficulty, sort=sort, limit=limit)


@router.get("/routes/{route_id}")
def get_route(
    route_id: int,
    _: dict[str, Any] = Depends(get_current_user),
    ctx: Any = Depends(get_ctx),
) -> dict[str, Any]:
    return hiking_service.get_route(ctx, route_id)


@router.get("/recommendations")
def recommendations(
    destination: str = Query(default="", max_length=30),
    limit: int = Query(default=3, ge=1, le=6),
    single_day: bool = Query(default=False),
    _: dict[str, Any] = Depends(get_current_user),
    ctx: Any = Depends(get_ctx),
) -> dict[str, Any]:
    routes = hiking_service.recommend_routes(ctx, destination=destination, limit=limit, single_day_only=single_day)
    return {"routes": routes, "destination": destination, "single_day": single_day, "data_note": hiking_service.DATA_NOTE}
