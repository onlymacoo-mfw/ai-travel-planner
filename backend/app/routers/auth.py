from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends

from ..deps import get_ctx, get_current_user
from ..services import user_service

router = APIRouter(prefix="/api/auth", tags=["认证"])


@router.get("/setup-status")
def setup_status(ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return user_service.setup_status(ctx)


@router.post("/register")
def register(payload: dict[str, Any] = Body(...), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return user_service.register(ctx, payload)


@router.post("/login")
def login(payload: dict[str, Any] = Body(...), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return user_service.login(ctx, payload)


@router.get("/me")
def me(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return {"user": user_service.public_user(user)}


@router.put("/profile")
def update_profile(payload: dict[str, Any] = Body(...), user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return {"user": user_service.update_profile(ctx, user["id"], payload)}


@router.post("/change-password")
def change_password(payload: dict[str, Any] = Body(...), user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    user_service.change_password(ctx, user["id"], payload)
    return {"ok": True, "message": "密码已修改"}
