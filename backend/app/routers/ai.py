from __future__ import annotations

import base64
import binascii
import re
from io import BytesIO
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response
from PIL import Image

from ..deps import get_ctx, get_current_user
from ..services import assistant_service, destination_service, llm, local_ai, planner_parser

router = APIRouter(prefix="/api/ai", tags=["AI 规划与助手"])

_IMAGE_DATA_RE = re.compile(r"^data:image/(png|jpeg|jpg|webp);base64,([A-Za-z0-9+/=\s]+)$", re.IGNORECASE)
_VIDEO_DATA_RE = re.compile(r"^data:video/(mp4|webm|quicktime|x-matroska);base64,([A-Za-z0-9+/=\s]+)$", re.IGNORECASE)
MAX_VISION_IMAGE_BYTES = 6 * 1024 * 1024
MAX_VISION_VIDEO_BYTES = 8 * 1024 * 1024


@router.get("/status")
async def ai_status(_: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    await local_ai.sync_builtin_models(ctx)
    functions = ["requirement_parsing", "deep_reasoning", "guide_generation", "summarization", "assistant", "image_generation"]
    local_status = await local_ai.health(ctx)
    return {
        "functions": {f: [m["name"] for m in llm.resolve_models(ctx, f)] for f in functions},
        "chat_ready": bool(llm.resolve_models(ctx, "assistant")),
        "image_ready": bool(llm.resolve_models(ctx, "image_generation")),
        "any_model_configured": bool(llm.list_models(ctx)),
        "local_ai_available": bool(local_status.get("available")),
    }


@router.post("/parse")
async def parse_requirement(payload: dict[str, Any] = Body(...), user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    text = str(payload.get("text") or "").strip()
    if not text:
        return {"constraints": planner_parser.parse_rules("")["constraints"], "parsed_fields": [], "missing_fields": ["destination", "start_date", "days", "budget"], "warnings": ["请输入旅行需求"], "method": "rules", "llm_used": False}
    if len(text) > 3000:
        from fastapi import HTTPException
        raise HTTPException(status_code=422, detail={"code": "prompt_too_long", "message": "需求描述请控制在 3000 字以内"})
    dests = destination_service.list_destinations(ctx)
    dest_names = [d["name"] for d in dests]
    prelim = planner_parser.parse_rules(text, destination_names=dest_names)
    dest_pois = []
    city = prelim["constraints"].get("destination")
    if city:
        row = destination_service.get_destination_by_name(ctx, city)
        if row:
            bundle = destination_service.get_bundle(ctx, row["id"])
            dest_pois = bundle["pois"] if bundle else []
    use_ai = bool(payload.get("use_ai", True))
    return await planner_parser.parse_requirements(ctx, text, destination_names=dest_names, dest_pois=dest_pois, use_llm=use_ai)


@router.post("/assistant")
async def assistant_chat(payload: dict[str, Any] = Body(...), user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return await assistant_service.chat(ctx, user, payload)


@router.get("/assistant/history")
def assistant_history(trip_id: int | None = Query(default=None), limit: int = Query(default=50, ge=1, le=200), user: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    if trip_id is not None:
        history = assistant_service.list_history(ctx, user["id"], trip_id=trip_id, limit=limit)
    else:
        history = assistant_service.list_history(ctx, user["id"], trip_id=None, limit=limit, standalone_only=True)
    return {"messages": history}


@router.post("/speech")
async def text_to_speech(payload: dict[str, Any] = Body(...), _: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> Response:
    text = str(payload.get("text") or "").strip()
    if not text:
        raise HTTPException(status_code=422, detail={"code": "validation_error", "message": "语音文本不能为空"})
    if len(text) > 1500:
        raise HTTPException(status_code=422, detail={"code": "validation_error", "message": "语音文本请控制在 1500 字以内"})
    try:
        speed = float(payload.get("speed") or 1.0)
    except (TypeError, ValueError):
        speed = 1.0
    result = await local_ai.speech(ctx, text, speed=speed, response_format="mp3")
    return Response(content=result["audio"], media_type=result["content_type"], headers={"Content-Disposition": "inline; filename=audio-guide.mp3", "Cache-Control": "no-store"})


@router.post("/vision")
async def vision_understand(payload: dict[str, Any] = Body(...), _: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    prompt = str(payload.get("prompt") or "").strip()[:1000] or "请用简洁的中文描述图片或视频里的内容；如果是旅行场景，请指出目的地特征、氛围和适合的旅行建议。"
    image_data = payload.get("image_data_url")
    video_data = payload.get("video_data_url")
    if bool(image_data) == bool(video_data):
        raise HTTPException(status_code=422, detail={"code": "validation_error", "message": "请只提供一张图片或一段视频。"})
    if image_data:
        if not isinstance(image_data, str):
            raise HTTPException(status_code=422, detail={"code": "validation_error", "message": "图片数据格式不正确"})
        match = _IMAGE_DATA_RE.match(image_data.strip())
        if not match:
            raise HTTPException(status_code=422, detail={"code": "validation_error", "message": "图片需为 PNG/JPG/WEBP 的 base64 Data URL"})
        try:
            raw = base64.b64decode(re.sub(r"\s+", "", match.group(2)), validate=True)
        except (binascii.Error, ValueError):
            raise HTTPException(status_code=422, detail={"code": "validation_error", "message": "图片 base64 数据无效"})
        if len(raw) > MAX_VISION_IMAGE_BYTES:
            raise HTTPException(status_code=413, detail={"code": "file_too_large", "message": "图片不能超过 6MB"})
        try:
            with Image.open(BytesIO(raw)) as img:
                img.verify()
        except Exception:
            raise HTTPException(status_code=422, detail={"code": "invalid_image", "message": "上传的文件不是有效图片"})
        result = await local_ai.vision(ctx, prompt, image_data_url=image_data.strip())
    else:
        if not isinstance(video_data, str):
            raise HTTPException(status_code=422, detail={"code": "validation_error", "message": "视频数据格式不正确"})
        match = _VIDEO_DATA_RE.match(video_data.strip())
        if not match:
            raise HTTPException(status_code=422, detail={"code": "validation_error", "message": "视频需为 MP4/WEBM/MOV 的 base64 Data URL"})
        approx_bytes = len(re.sub(r"\s+", "", match.group(2))) * 3 // 4
        if approx_bytes > MAX_VISION_VIDEO_BYTES:
            raise HTTPException(status_code=413, detail={"code": "file_too_large", "message": "视频不能超过 8MB（本地网关会抽取 4 帧进行理解）"})
        try:
            base64.b64decode(re.sub(r"\s+", "", match.group(2))[:64] + "==", validate=False)
        except (binascii.Error, ValueError):
            raise HTTPException(status_code=422, detail={"code": "validation_error", "message": "视频 base64 数据无效"})
        result = await local_ai.vision(ctx, prompt, video_data_url=video_data.strip())
    return {
        "reply": result["content"], "model": result["model"], "model_label": "本地 Qwen3-VL 2B",
        "usage": result.get("usage") or {}, "kind": "video" if video_data else "image",
    }
