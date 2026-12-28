from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, File, Query, UploadFile

from ..deps import get_ctx, get_current_user
from ..services import knowledge_service

router = APIRouter(prefix="/api/knowledge", tags=["个人旅行知识库"])


@router.get("")
async def list_items(
    type: str | None = Query(default=None),
    q: str | None = Query(default=None),
    destination: str | None = Query(default=None),
    deep: bool = Query(default=False, description="使用内置本地 BGE 向量 + 重排（较慢，需要本地 AI 网关在线）"),
    user: dict[str, Any] = Depends(get_current_user),
    ctx: Any = Depends(get_ctx),
) -> dict[str, Any]:
    return await knowledge_service.list_items(ctx, user["id"], type_filter=type, q=q, destination=destination, deep=deep)


@router.post("")
def create_item(payload: dict[str, Any] = Body(...), user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return {"item": knowledge_service.create_item(ctx, user["id"], payload)}


@router.get("/preferences")
def get_preferences(user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return {"preferences": knowledge_service.get_preferences(ctx, user["id"])}


@router.put("/preferences")
def save_preferences(payload: dict[str, Any] = Body(...), user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return {"preferences": knowledge_service.save_preferences(ctx, user["id"], payload)}


@router.get("/stats")
def stats(user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return knowledge_service.stats(ctx, user["id"])


@router.post("/upload-photo")
async def upload_photo(file: UploadFile = File(...), _: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    max_read = knowledge_service.MAX_UPLOAD_BYTES + 1
    data = await file.read(max_read)
    path = knowledge_service.save_knowledge_photo(ctx, data)
    return {"image_path": path, "url": path}


@router.post("/import-trip/{trip_id}")
def import_trip(trip_id: int, user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return {"item": knowledge_service.import_trip(ctx, user["id"], trip_id)}


@router.put("/{item_id}")
def update_item(item_id: int, payload: dict[str, Any] = Body(...), user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return {"item": knowledge_service.update_item(ctx, item_id, user["id"], payload)}


@router.delete("/{item_id}")
def delete_item(item_id: int, user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    knowledge_service.delete_item(ctx, item_id, user["id"])
    return {"ok": True}
