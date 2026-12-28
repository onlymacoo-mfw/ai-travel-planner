"""AI image generation persistence and gallery management."""
from __future__ import annotations

import base64
import binascii
import logging
import re
from io import BytesIO
from pathlib import Path
from typing import Any

from PIL import Image

from ..db import now_iso
from . import llm
from .trip_service import get_trip_access

logger = logging.getLogger(__name__)

RATIOS = {"1:1", "16:9", "9:16", "4:3", "3:4"}


class MediaError(RuntimeError):
    def __init__(self, message: str, *, code: str = "media_error", status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


def list_assets(ctx: Any, user_id: int, limit: int = 100) -> list[dict[str, Any]]:
    conn = ctx.db.connect()
    try:
        rows = conn.execute("SELECT * FROM media_assets WHERE user_id = ? ORDER BY id DESC LIMIT ?", (user_id, max(1, min(limit, 200)))).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


async def generate(ctx: Any, user: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    prompt = str(payload.get("prompt") or "").strip()
    if len(prompt) < 2:
        raise MediaError("请输入图片描述", code="validation_error", status=422)
    if len(prompt) > 1000:
        raise MediaError("图片描述请控制在 1000 字以内", code="validation_error", status=422)
    ratio = payload.get("ratio") if payload.get("ratio") in RATIOS else "1:1"
    style = str(payload.get("style") or "").strip()[:60]
    trip_id = payload.get("trip_id")
    if trip_id is not None:
        try:
            trip_id = int(trip_id)
        except (TypeError, ValueError):
            raise MediaError("trip_id 无效", code="validation_error", status=422)
        get_trip_access(ctx, trip_id, user)  # raises if no access
    reference_image = None
    raw_ref = payload.get("reference_image")
    if raw_ref not in (None, ""):
        if not isinstance(raw_ref, str):
            raise MediaError("参考图数据格式不正确", code="validation_error", status=422)
        match = re.match(r"^data:image/(png|jpeg|jpg|webp);base64,([A-Za-z0-9+/=\s]+)$", raw_ref.strip(), re.IGNORECASE)
        if not match:
            raise MediaError("参考图需为 PNG/JPG/WEBP 图片", code="validation_error", status=422)
        try:
            ref_bytes = base64.b64decode(re.sub(r"\s+", "", match.group(2)), validate=True)
        except (binascii.Error, ValueError) as exc:
            raise MediaError("参考图数据无效", code="validation_error", status=422) from exc
        if len(ref_bytes) > 4 * 1024 * 1024:
            raise MediaError("参考图不能超过 4MB", code="file_too_large", status=413)
        try:
            with Image.open(BytesIO(ref_bytes)) as img:
                img.verify()
        except Exception as exc:
            raise MediaError("参考图不是有效图片", code="invalid_image", status=422) from exc
        reference_image = raw_ref.strip()
    try:
        result = await llm.generate_image(ctx, prompt, ratio=ratio, style=style, reference_image=reference_image)
    except llm.ModelNotConfigured as exc:
        raise MediaError(str(exc), code="model_not_configured", status=400) from exc
    except llm.ModelError as exc:
        raise MediaError(str(exc), code=exc.code, status=exc.status) from exc
    conn = ctx.db.connect()
    try:
        cur = conn.execute(
            """
            INSERT INTO media_assets (user_id, trip_id, prompt, style, ratio, file_path, provider_model, revised_prompt, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (user["id"], trip_id, prompt, style, ratio, result["file_path"], result.get("provider_model", ""), result.get("revised_prompt"), now_iso()),
        )
        asset_id = int(cur.lastrowid)
        if trip_id and payload.get("set_as_cover"):
            conn.execute("UPDATE trips SET cover_image = ?, updated_at = ? WHERE id = ? AND owner_id = ?", (result["file_path"], now_iso(), trip_id, user["id"]))
        conn.commit()
        row = conn.execute("SELECT * FROM media_assets WHERE id = ?", (asset_id,)).fetchone()
    finally:
        conn.close()
    return dict(row)


def delete_asset(ctx: Any, asset_id: int, user_id: int) -> None:
    conn = ctx.db.connect()
    try:
        row = conn.execute("SELECT * FROM media_assets WHERE id = ? AND user_id = ?", (asset_id, user_id)).fetchone()
        if not row:
            raise MediaError("图片不存在", code="not_found", status=404)
        conn.execute("DELETE FROM media_assets WHERE id = ? AND user_id = ?", (asset_id, user_id))
        conn.commit()
        file_path = row["file_path"] or ""
    finally:
        conn.close()
    prefix = "/uploads/generated/"
    if file_path.startswith(prefix):
        target = (ctx.uploads_dir / "generated" / Path(file_path[len(prefix):]).name).resolve()
        base = (ctx.uploads_dir / "generated").resolve()
        if base in target.parents and target.is_file():
            try:
                target.unlink()
            except OSError:
                logger.warning("Failed to delete generated file %s", target)


def attach_to_trip(ctx: Any, asset_id: int, user: dict[str, Any], trip_id: int) -> dict[str, Any]:
    conn = ctx.db.connect()
    try:
        row = conn.execute("SELECT * FROM media_assets WHERE id = ? AND user_id = ?", (asset_id, user["id"])).fetchone()
    finally:
        conn.close()
    if not row:
        raise MediaError("图片不存在", code="not_found", status=404)
    _, role = get_trip_access(ctx, trip_id, user)
    if role not in ("owner", "editor"):
        raise MediaError("没有编辑该行程的权限", code="forbidden", status=403)
    conn = ctx.db.connect()
    try:
        conn.execute("UPDATE trips SET cover_image = ?, updated_at = ? WHERE id = ?", (row["file_path"], now_iso(), trip_id))
        conn.execute("UPDATE media_assets SET trip_id = ? WHERE id = ?", (trip_id, asset_id))
        conn.commit()
    finally:
        conn.close()
    return {"trip_id": trip_id, "cover_image": row["file_path"], "asset_id": asset_id}
