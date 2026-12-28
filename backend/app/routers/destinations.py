from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query

from ..db import now_iso
from ..deps import get_ctx, get_current_user
from ..services import destination_service, weather_service

router = APIRouter(prefix="/api/destinations", tags=["目的地研究"])


@router.get("")
def list_destinations(q: str | None = Query(default=None), _: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    items = destination_service.list_destinations(ctx, q)
    return {"destinations": items, "total": len(items)}


@router.get("/{destination_id}")
def get_destination(destination_id: int, _: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    bundle = destination_service.get_bundle(ctx, destination_id)
    if not bundle:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "目的地不存在"})
    return bundle


@router.post("/{destination_id}/research")
async def research(destination_id: int, payload: dict[str, Any] = Body(default={}), user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    dest = destination_service.get_destination_row(ctx, destination_id)
    if not dest:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "目的地不存在"})
    report = await destination_service.research_destination(
        ctx, dest, user_id=user["id"], use_llm=bool(payload.get("use_llm", True))
    )
    return {"report": report, "bundle": destination_service.get_bundle(ctx, destination_id)}


@router.post("/quick-research")
async def quick_research(payload: dict[str, Any] = Body(...), user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    city = str(payload.get("city") or "").strip()
    if len(city) < 2 or len(city) > 20:
        raise HTTPException(status_code=422, detail={"code": "validation_error", "message": "请输入 2-20 个字的城市名称"})
    cleaned = re.sub(r"市$", "", city) if len(city) > 2 else city
    dest = destination_service.get_destination_by_name(ctx, cleaned)
    if not dest:
        geo = await weather_service.geocode_city(ctx, cleaned)
        if not geo:
            raise HTTPException(status_code=404, detail={"code": "destination_not_found", "message": f"未能识别城市“{city}”，请检查名称后重试"})
        now = now_iso()
        conn = ctx.db.connect()
        try:
            existing = conn.execute("SELECT * FROM destinations WHERE name = ?", (cleaned,)).fetchone()
            if existing:
                dest = dict(existing)
            else:
                cur = conn.execute(
                    """
                    INSERT INTO destinations
                    (name, province, country, description, history_culture, best_season, transport_overview, tips,
                     lat, lon, is_seed, source_name, source_url, credibility, last_verified_at, created_at, updated_at)
                    VALUES (?, ?, ?, ?, '', '', '', '', ?, ?, 0, 'Open-Meteo Geocoding', 'https://open-meteo.com/', '待核实（动态创建）', ?, ?, ?)
                    """,
                    (cleaned, geo.get("admin1", ""), geo.get("country", ""), f"{cleaned}（由实时联网检索动态创建，结构化信息需核实）", geo["lat"], geo["lon"], now, now, now),
                )
                dest_id = int(cur.lastrowid)
                conn.commit()
                dest = destination_service.get_destination_row(ctx, dest_id)
        finally:
            conn.close()
    report = await destination_service.research_destination(ctx, dest, user_id=user["id"], use_llm=bool(payload.get("use_llm", True)))
    return {"report": report, "bundle": destination_service.get_bundle(ctx, dest["id"])}
