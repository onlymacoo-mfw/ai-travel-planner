from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends

from ..deps import get_ctx, get_current_user, require_admin
from ..services import llm, local_ai

router = APIRouter(prefix="/api/models", tags=["模型管理"])

FUNCTION_LABELS = {
    "requirement_parsing": "旅游需求理解",
    "deep_reasoning": "深度推理",
    "guide_generation": "攻略生成",
    "summarization": "信息总结/目的地研究",
    "assistant": "AI 对话助手",
    "image_generation": "图片生成",
    "video_generation": "视频生成（预留）",
    "embedding": "向量嵌入（预留）",
}
MODEL_TYPE_LABELS = {
    "chat": "通用对话", "reasoning": "深度推理", "multimodal": "多模态对话",
    "image": "图片生成", "video": "视频生成（预留）", "embedding": "向量嵌入（预留）",
}


@router.get("")
async def list_models(_: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    await local_ai.sync_builtin_models(ctx)
    return {
        "models": llm.list_models(ctx),
        "routes": llm.get_routes(ctx),
        "functions": [{"key": k, "label": v} for k, v in FUNCTION_LABELS.items()],
        "model_types": [{"key": k, "label": v} for k, v in MODEL_TYPE_LABELS.items()],
    }


@router.post("")
def create_model(payload: dict[str, Any] = Body(...), _: dict[str, Any] = Depends(require_admin), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return {"model": llm.create_model(ctx, payload)}


@router.put("/routes")
def set_routes(payload: dict[str, Any] = Body(...), _: dict[str, Any] = Depends(require_admin), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    routes = payload.get("routes")
    if not isinstance(routes, dict):
        return {"routes": llm.get_routes(ctx)}
    return {"routes": llm.set_routes(ctx, routes)}


@router.put("/{model_pk}")
def update_model(model_pk: int, payload: dict[str, Any] = Body(...), _: dict[str, Any] = Depends(require_admin), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return {"model": llm.update_model(ctx, model_pk, payload)}


@router.delete("/{model_pk}")
def delete_model(model_pk: int, _: dict[str, Any] = Depends(require_admin), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    llm.delete_model(ctx, model_pk)
    return {"ok": True}


@router.post("/{model_pk}/test-connection")
async def test_connection(model_pk: int, _: dict[str, Any] = Depends(require_admin), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return await llm.test_model_connection(ctx, model_pk)


@router.post("/{model_pk}/test-call")
async def test_call(model_pk: int, _: dict[str, Any] = Depends(require_admin), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return await llm.test_model_call(ctx, model_pk)


@router.post("/{model_pk}/default")
def set_default(model_pk: int, _: dict[str, Any] = Depends(require_admin), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return {"model": llm.set_default_model(ctx, model_pk)}
