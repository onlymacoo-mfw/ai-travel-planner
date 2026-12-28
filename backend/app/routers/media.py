from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends

from ..deps import get_ctx, get_current_user
from ..services import media_service

router = APIRouter(prefix="/api/media", tags=["AI 图片生成"])


@router.get("")
def list_media(user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return {"assets": media_service.list_assets(ctx, user["id"])}


@router.post("/generate")
async def generate_media(payload: dict[str, Any] = Body(...), user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    asset = await media_service.generate(ctx, user, payload)
    return {"asset": asset}


@router.delete("/{asset_id}")
def delete_media(asset_id: int, user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    media_service.delete_asset(ctx, asset_id, user["id"])
    return {"ok": True}


@router.post("/{asset_id}/cover")
def attach_cover(asset_id: int, payload: dict[str, Any] = Body(...), user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    try:
        trip_id = int(payload.get("trip_id"))
    except (TypeError, ValueError):
        from fastapi import HTTPException
        raise HTTPException(status_code=422, detail={"code": "validation_error", "message": "trip_id 无效"})
    return media_service.attach_to_trip(ctx, asset_id, user, trip_id)
