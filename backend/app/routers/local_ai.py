from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from ..deps import get_ctx, get_current_user, require_admin
from ..services import llm, local_ai

router = APIRouter(prefix="/api/local-ai", tags=["内置本地模型"])


def _payload(ctx: Any, status: dict[str, Any]) -> dict[str, Any]:
    gateway_models = set(status.get("models") or [])
    builtins = {
        (m.get("provider"), m.get("model_id")): m for m in llm.list_models(ctx)
    }
    capabilities = []
    for info in local_ai.CAPABILITY_INFO:
        model_row = builtins.get((local_ai.LOCAL_PROVIDER, info["model_id"]))
        capabilities.append({
            **info,
            "present_in_gateway": info["model_id"] in gateway_models,
            "registered_model_id": model_row["id"] if model_row else None,
            "enabled": bool(model_row and model_row.get("enabled")),
        })
    return {
        **status,
        "gateway_base": local_ai.LOCAL_GATEWAY_BASE,
        "gateway_label": local_ai.LOCAL_GATEWAY_LABEL,
        "builtin_models": [
            {
                "model_id": s["model_id"], "name": s["name"], "capability": s["capability"],
                "label": s["label"], "model_type": s["model_type"],
            }
            for s in local_ai.BUILTIN_MODEL_SPECS
        ],
        "capabilities": capabilities,
        "hint": (
            "当前部署未启用内置本地模型（云端 Web 部署默认不提供本机模型）；语音导览、图片/视频理解、本地生图等内置本地能力仅桌面版可用。如需 AI 对话/摘要，请在「模型管理」配置云端模型。"
            if not getattr(ctx, "local_ai_enabled", True) else
            "本地 AI 网关在线：已自动接入内置模型，无需 API Key。"
            if status.get("available") else
            f"未检测到本地 AI 网关（{local_ai.LOCAL_GATEWAY_LABEL}）。请先启动本机本地模型服务（监听 127.0.0.1:{local_ai.LOCAL_GATEWAY_PORT}），再点击“重新检测”。"
        ),
    }


@router.get("/status")
async def local_ai_status(_: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    status = await local_ai.sync_builtin_models(ctx)
    return _payload(ctx, status)


@router.post("/refresh")
async def local_ai_refresh(_: dict[str, Any] = Depends(require_admin), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    status = await local_ai.sync_builtin_models(ctx, force=True)
    return _payload(ctx, status)
