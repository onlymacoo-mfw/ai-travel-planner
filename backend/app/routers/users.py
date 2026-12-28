from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends

from ..deps import get_ctx, require_admin
from ..services import user_service

router = APIRouter(prefix="/api/users", tags=["用户与权限"])


@router.get("")
def list_users(_: dict[str, Any] = Depends(require_admin), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return {"users": user_service.list_users(ctx)}


@router.put("/{user_id}")
def update_user(user_id: int, payload: dict[str, Any] = Body(...), actor: dict[str, Any] = Depends(require_admin), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return {"user": user_service.update_user(ctx, actor["id"], user_id, payload)}
