from __future__ import annotations

import io
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse

from ..deps import get_ctx
from ..services import export_service, trip_service

router = APIRouter(prefix="/api/public", tags=["公开分享"])


@router.get("/guide/{token}")
def public_guide(token: str, ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return trip_service.get_public_guide(ctx, token)


@router.get("/guide/{token}/export")
def public_guide_export(token: str, format: str = Query(default="pdf"), ctx: Any = Depends(get_ctx)) -> StreamingResponse:
    guide = trip_service.get_public_guide(ctx, token)
    plan = guide.get("plan")
    if not plan:
        raise HTTPException(status_code=422, detail={"code": "no_plan", "message": "该分享暂无方案"})
    try:
        data, filename, media_type = export_service.export_plan(guide, plan, format)
    except export_service.ExportError as exc:
        raise HTTPException(status_code=422, detail={"code": "export_error", "message": str(exc)})
    headers = {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"}
    return StreamingResponse(io.BytesIO(data), media_type=media_type, headers=headers)
