from __future__ import annotations

import io
import ipaddress
import json
import os
import platform
import re
import socket
import sys
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote, urlsplit

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import StreamingResponse

from .. import __version__
from ..config import APP_NAME, APP_NAME_EN
from ..db import now_iso
from ..deps import get_ctx, get_current_user, require_admin
from ..net import URLNotAllowed, safe_request, validate_public_url
from ..services import backup_service, llm, plugin_service, settings_service, sync_service

router = APIRouter(prefix="/api", tags=["系统设置"])


def _lan_ips() -> list[str]:
    ips: set[str] = set()
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.connect(("8.8.8.8", 80))
            ips.add(sock.getsockname()[0])
        finally:
            sock.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    result = []
    for ip in ips:
        try:
            addr = ipaddress.ip_address(ip)
            if addr.version == 4 and not addr.is_loopback and not addr.is_link_local and not addr.is_unspecified:
                result.append(ip)
        except ValueError:
            continue
    return sorted(result)


def _network_payload(ctx: Any, request: Request) -> dict[str, Any]:
    port = getattr(ctx, "port", None) or request.url.port or int(os.environ.get("ATP_PORT", "8765"))
    ips = _lan_ips()
    lan_urls = [f"http://{ip}:{port}" for ip in ips]
    return {
        "port": port,
        "lan_ips": ips,
        "lan_urls": lan_urls,
        "primary_lan_url": lan_urls[0] if lan_urls else None,
        "localhost_url": f"http://127.0.0.1:{port}",
        "mobile_hint": "手机与电脑连接同一 Wi-Fi 后，扫描二维码并登录同一账号即可查看、创建和修改行程。" if lan_urls else "未检测到局域网 IP，请确认电脑已连接 Wi-Fi/局域网。",
    }


@router.get("/system/network")
def network_info(request: Request, _: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return _network_payload(ctx, request)


@router.get("/settings/public")
def public_settings(_: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    pub = settings_service.public_services(ctx)
    return {
        "map": {"provider": pub["map"]["provider"], "tile_url": pub["map"]["tile_url"]},
        "search_provider": pub["search"]["provider"],
        "llm_ready": bool(llm.resolve_models(ctx, "assistant")),
        "image_ready": bool(llm.resolve_models(ctx, "image_generation")),
    }


@router.get("/system/info")
def system_info(request: Request, _: dict[str, Any] = Depends(get_current_user), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    db_size = ctx.db.path.stat().st_size if ctx.db.path.exists() else 0
    uploads = sum(1 for p in ctx.uploads_dir.rglob("*") if p.is_file()) if ctx.uploads_dir.exists() else 0
    started = getattr(ctx, "started_at", None)
    return {
        "app_name": APP_NAME, "app_name_en": APP_NAME_EN, "version": __version__,
        "python": sys.version.split()[0], "platform": platform.platform(),
        "data_dir": str(ctx.data_dir), "db_size_bytes": db_size, "upload_files": uploads,
        "started_at": started, "server_time": now_iso(), "network": _network_payload(ctx, request),
    }


@router.get("/system/logs")
def system_logs(lines: int = Query(default=200, ge=1, le=1000), _: dict[str, Any] = Depends(require_admin), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    log_path = ctx.logs_dir / "app.log"
    if not log_path.is_file():
        return {"lines": [], "total_bytes": 0}
    size = log_path.stat().st_size
    with log_path.open("rb") as fh:
        fh.seek(max(0, size - 400_000))
        raw = fh.read().decode("utf-8", errors="replace")
    rows = raw.splitlines()[-lines:]
    rows = [re.sub(r"sk-[A-Za-z0-9_\-]{6,}", "sk-***", r) for r in rows]
    return {"lines": rows, "total_bytes": size}


# ---------------- backups ----------------

@router.get("/system/backups")
def list_backups(_: dict[str, Any] = Depends(require_admin), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return {"backups": backup_service.list_local_backups(ctx)}


@router.post("/system/backups")
def create_backup(payload: dict[str, Any] = Body(...), _: dict[str, Any] = Depends(require_admin), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return backup_service.create_local_backup(ctx, str(payload.get("passphrase") or ""))


@router.get("/system/backups/{filename}/download")
def download_backup(filename: str, _: dict[str, Any] = Depends(require_admin), ctx: Any = Depends(get_ctx)) -> StreamingResponse:
    blob = backup_service.read_local_backup(ctx, filename)
    headers = {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"}
    return StreamingResponse(io.BytesIO(blob), media_type="application/octet-stream", headers=headers)


@router.post("/system/backups/restore")
async def restore_backup(file: UploadFile = File(...), passphrase: str = Form(...), _: dict[str, Any] = Depends(require_admin), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    blob = await file.read(backup_service.MAX_BACKUP_BYTES + 1)
    if len(blob) > backup_service.MAX_BACKUP_BYTES:
        raise HTTPException(status_code=413, detail={"code": "file_too_large", "message": "备份文件过大"})
    return backup_service.restore_backup_bytes(ctx, blob, passphrase)


@router.post("/system/backups/restore-local")
def restore_local(payload: dict[str, Any] = Body(...), _: dict[str, Any] = Depends(require_admin), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    filename = str(payload.get("filename") or "")
    blob = backup_service.read_local_backup(ctx, filename)
    return backup_service.restore_backup_bytes(ctx, blob, str(payload.get("passphrase") or ""))


@router.delete("/system/backups/{filename}")
def delete_backup(filename: str, _: dict[str, Any] = Depends(require_admin), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    backup_service.delete_local_backup(ctx, filename)
    return {"ok": True}


# ---------------- service settings ----------------

def _validate_http_url(value: str, label: str, *, resolve: bool = True) -> str:
    value = value.strip()
    if not value:
        return ""
    try:
        validate_public_url(value, resolve=resolve)
    except URLNotAllowed as exc:
        raise HTTPException(status_code=422, detail={"code": "invalid_url", "message": f"{label}不可用：{exc}"})
    return value


def _sanitize_patch(payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise HTTPException(status_code=422, detail={"code": "validation_error", "message": "配置格式不正确"})
    out: dict[str, Any] = {}
    if isinstance(payload.get("map"), dict):
        m_in, m = payload["map"], {}
        if m_in.get("provider") in ("osm", "amap"):
            m["provider"] = m_in["provider"]
        if isinstance(m_in.get("tile_url"), str) and m_in["tile_url"].strip():
            tile = m_in["tile_url"].strip()
            parts = urlsplit(tile)
            if parts.scheme not in ("http", "https") or not parts.netloc or len(tile) > 300:
                raise HTTPException(status_code=422, detail={"code": "invalid_url", "message": "地图瓦片地址必须是合法的 http/https URL"})
            m["tile_url"] = tile
        for key in ("amap_js_key", "amap_web_key", "amap_security_code", "clear_amap_web_key", "clear_amap_security_code"):
            if key in m_in:
                m[key] = str(m_in[key] or "").strip()[:300] if key.startswith("amap_") and not key.startswith("clear_") else bool(m_in[key])
        out["map"] = m
    if isinstance(payload.get("weather"), dict):
        w_in, w = payload["weather"], {}
        if w_in.get("provider") in ("open-meteo", "amap"):
            w["provider"] = w_in["provider"]
        if "amap_weather_key" in w_in:
            w["amap_weather_key"] = str(w_in["amap_weather_key"] or "").strip()[:300]
        if "clear_amap_weather_key" in w_in:
            w["clear_amap_weather_key"] = bool(w_in["clear_amap_weather_key"])
        out["weather"] = w
    if isinstance(payload.get("search"), dict):
        s_in, s = payload["search"], {}
        if s_in.get("provider") in ("baidu", "so360", "bing_rss", "tavily", "serper", "bocha"):
            s["provider"] = s_in["provider"]
        for key in ("tavily_key", "serper_key", "bocha_key"):
            if key in s_in:
                s[key] = str(s_in[key] or "").strip()[:500]
            if f"clear_{key}" in s_in:
                s[f"clear_{key}"] = bool(s_in[f"clear_{key}"])
        out["search"] = s
    if isinstance(payload.get("sync"), dict):
        y_in, y = payload["sync"], {}
        if "enabled" in y_in:
            y["enabled"] = bool(y_in["enabled"])
        if "webdav_url" in y_in:
            url = str(y_in["webdav_url"] or "").strip()
            y["webdav_url"] = _validate_http_url(url, "WebDAV 地址") if url else ""
        if "username" in y_in:
            y["username"] = str(y_in["username"] or "").strip()[:100]
        if "auth_value" in y_in:
            y["auth_value"] = str(y_in["auth_value"] or "").strip()[:500]
        if "clear_auth_value" in y_in:
            y["clear_auth_value"] = bool(y_in["clear_auth_value"])
        if "remote_path" in y_in:
            rp = str(y_in["remote_path"] or "").strip()
            if ".." in rp or len(rp) > 200 or "\\" in rp:
                raise HTTPException(status_code=422, detail={"code": "validation_error", "message": "远程路径不合法"})
            y["remote_path"] = rp
        out["sync"] = y
    if isinstance(payload.get("general"), dict):
        g_in = payload["general"]
        g = {}
        if "update_feed_url" in g_in:
            url = str(g_in["update_feed_url"] or "").strip()
            g["update_feed_url"] = _validate_http_url(url, "更新源地址") if url else ""
        out["general"] = g
    return out


@router.get("/settings/services")
def get_services(_: dict[str, Any] = Depends(require_admin), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return settings_service.public_services(ctx)


@router.put("/settings/services")
def update_services(payload: dict[str, Any] = Body(...), _: dict[str, Any] = Depends(require_admin), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    patch = _sanitize_patch(payload)
    settings_service.update_services(ctx, patch)
    return settings_service.public_services(ctx)


# ---------------- cloud sync ----------------

@router.post("/sync/test")
async def sync_test(_: dict[str, Any] = Depends(require_admin), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return await sync_service.test_connection(ctx)


@router.post("/sync/upload")
async def sync_upload(payload: dict[str, Any] = Body(default={}), _: dict[str, Any] = Depends(require_admin), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return await sync_service.upload_sync(ctx, payload.get("passphrase"))


@router.post("/sync/download")
async def sync_download(payload: dict[str, Any] = Body(default={}), _: dict[str, Any] = Depends(require_admin), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return await sync_service.download_sync(ctx, payload.get("passphrase"))


# ---------------- plugins & updates ----------------

@router.get("/plugins")
def list_plugins(_: dict[str, Any] = Depends(require_admin), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    return {"plugins": plugin_service.list_plugins(ctx)}


@router.put("/plugins/{plugin_id}")
def set_plugin(plugin_id: str, payload: dict[str, Any] = Body(...), _: dict[str, Any] = Depends(require_admin), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    try:
        result = plugin_service.set_plugin_enabled(ctx, plugin_id, bool(payload.get("enabled")))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": "plugin_error", "message": str(exc)})
    return {"plugin": result, "plugins": plugin_service.list_plugins(ctx)}


def _version_tuple(v: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", v or "")
    return tuple(int(n) for n in nums[:4]) if nums else (0,)


@router.get("/system/update-check")
async def update_check(_: dict[str, Any] = Depends(require_admin), ctx: Any = Depends(get_ctx)) -> dict[str, Any]:
    feed = settings_service.public_services(ctx)["general"].get("update_feed_url") or ""
    if not feed:
        return {"configured": False, "current_version": __version__, "message": "尚未配置更新源。当前版本为 {0}，升级方式见《后续版本升级说明》。".format(__version__)}
    try:
        resp = await safe_request(ctx, "GET", feed, timeout=15, max_bytes=500_000)
    except URLNotAllowed as exc:
        raise HTTPException(status_code=422, detail={"code": "invalid_url", "message": str(exc)})
    except Exception as exc:
        raise HTTPException(status_code=502, detail={"code": "update_check_failed", "message": f"检查更新失败：{type(exc).__name__}"})
    if resp.status_code >= 400:
        raise HTTPException(status_code=502, detail={"code": "update_check_failed", "message": f"更新源返回 HTTP {resp.status_code}"})
    try:
        data = resp.json()
        latest = str(data.get("version") or "")
        if not latest:
            raise ValueError("missing version")
    except (ValueError, TypeError):
        raise HTTPException(status_code=502, detail={"code": "invalid_feed", "message": "更新源返回的版本信息格式不正确"})
    has_update = _version_tuple(latest) > _version_tuple(__version__)
    download_url = str(data.get("download_url") or "").strip()
    if download_url:
        try:
            validate_public_url(download_url)
        except URLNotAllowed:
            download_url = ""
    return {
        "configured": True, "current_version": __version__, "latest_version": latest, "has_update": has_update,
        "notes": str(data.get("notes") or "")[:1000], "download_url": download_url,
        "checked_at": now_iso(), "message": "发现新版本 " + latest if has_update else "当前已是最新版本。",
    }
