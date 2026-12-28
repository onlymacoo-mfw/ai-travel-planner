"""Encrypted snapshot sync over user-provided WebDAV (e.g. Jianguoyun / Nextcloud)."""
from __future__ import annotations

import base64
import logging
from typing import Any

import httpx

from ..db import now_iso
from ..net import URLNotAllowed, safe_request, validate_public_url
from . import backup_service, settings_service

logger = logging.getLogger(__name__)


class SyncError(RuntimeError):
    def __init__(self, message: str, *, code: str = "sync_error", status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


def _auth_headers(cfg: dict[str, Any], extra: dict[str, str] | None = None) -> dict[str, str]:
    headers: dict[str, str] = {"User-Agent": "AITravelPlanner/1.0"}
    if extra:
        headers.update(extra)
    if cfg.get("username") or cfg.get("auth_value"):
        raw = f"{cfg.get('username', '')}:{cfg.get('auth_value', '')}".encode("utf-8")
        headers["Authorization"] = "Basic " + base64.b64encode(raw).decode("ascii")
    return headers


def _clean_remote_path(path: str) -> str:
    raw = (path or "/aitravelplanner/backup.atpsync").strip().replace("\\", "/")
    parts = [p for p in raw.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise SyncError("远程路径不能包含 ..", code="validation_error", status=422)
    if not parts:
        raise SyncError("远程文件路径不能为空", code="validation_error", status=422)
    if any(len(p) > 100 for p in parts):
        raise SyncError("远程路径过长", code="validation_error", status=422)
    return "/" + "/".join(parts)


def _base_url(cfg: dict[str, Any]) -> str:
    url = str(cfg.get("webdav_url") or "").strip().rstrip("/")
    if not url:
        raise SyncError("请先在“系统设置 → 云端同步”填写 WebDAV 地址", code="not_configured", status=422)
    try:
        validate_public_url(url)
    except URLNotAllowed as exc:
        raise SyncError(f"WebDAV 地址不可用：{exc}", code="invalid_url", status=422) from exc
    return url


def _join(base: str, rel: str) -> str:
    return base.rstrip("/") + "/" + rel.lstrip("/")


def _passphrase(ctx: Any, cfg: dict[str, Any], explicit: str | None) -> str:
    phrase = (explicit or "").strip() or cfg.get("auth_value") or ""
    if len(phrase) < 6:
        raise SyncError("请设置至少 6 位的同步加密口令（或配置 WebDAV 凭据作为加密口令）", code="weak_passphrase", status=422)
    return phrase


async def test_connection(ctx: Any) -> dict[str, Any]:
    cfg = settings_service.get_sync_config(ctx)
    base = _base_url(cfg)
    headers = _auth_headers(cfg, {"Depth": "0", "Content-Type": "application/xml; charset=utf-8"})
    body = b'<?xml version="1.0" encoding="utf-8"?><d:propfind xmlns:d="DAV:"><d:prop><d:resourcetype/></d:prop></d:propfind>'
    try:
        resp = await safe_request(ctx, "PROPFIND", base + "/", headers=headers, data=body, timeout=20, max_bytes=500_000)
        if resp.status_code in (405, 501):
            resp = await safe_request(ctx, "OPTIONS", base + "/", headers=_auth_headers(cfg), timeout=20, max_bytes=200_000)
    except URLNotAllowed as exc:
        raise SyncError(f"WebDAV 地址被安全策略拒绝：{exc}", code="invalid_url", status=422) from exc
    except httpx.TimeoutException as exc:
        raise SyncError("连接 WebDAV 超时，请检查地址与网络", code="timeout", status=504) from exc
    except httpx.HTTPError as exc:
        raise SyncError(f"无法连接 WebDAV：{type(exc).__name__}", code="network_error", status=502) from exc
    if resp.status_code in (401, 403):
        raise SyncError("WebDAV 鉴权失败（401/403），请检查用户名与应用密码", code="auth_failed", status=400)
    if resp.status_code >= 400:
        raise SyncError(f"WebDAV 连接失败：HTTP {resp.status_code}", code="upstream_error", status=502)
    return {"ok": True, "message": "WebDAV 连接成功（HTTP {}）".format(resp.status_code), "http_status": resp.status_code}


async def _ensure_dirs(ctx: Any, cfg: dict[str, Any], base: str, remote_path: str) -> None:
    parts = [p for p in remote_path.split("/") if p]
    current = ""
    for folder in parts[:-1]:
        current += "/" + folder
        url = _join(base, current) + "/"
        try:
            resp = await safe_request(ctx, "MKCOL", url, headers=_auth_headers(cfg), timeout=20, max_bytes=100_000)
        except (URLNotAllowed, httpx.HTTPError) as exc:
            raise SyncError(f"创建远程目录失败：{type(exc).__name__}", code="network_error", status=502) from exc
        if resp.status_code in (401, 403):
            raise SyncError("WebDAV 鉴权失败，无法创建目录", code="auth_failed", status=400)
        if resp.status_code not in (200, 201, 204, 301, 302, 405):
            raise SyncError(f"创建远程目录失败：HTTP {resp.status_code}", code="upstream_error", status=502)


async def upload_sync(ctx: Any, passphrase: str | None = None) -> dict[str, Any]:
    cfg = settings_service.get_sync_config(ctx)
    base = _base_url(cfg)
    phrase = _passphrase(ctx, cfg, passphrase)
    remote_path = _clean_remote_path(cfg.get("remote_path", ""))
    blob, manifest = backup_service.create_backup_bytes(ctx, phrase)
    await _ensure_dirs(ctx, cfg, base, remote_path)
    url = _join(base, remote_path)
    try:
        resp = await safe_request(
            ctx, "PUT", url, headers=_auth_headers(cfg, {"Content-Type": "application/octet-stream"}),
            data=blob, timeout=90, max_bytes=300_000, max_redirects=3,
        )
    except URLNotAllowed as exc:
        raise SyncError(f"WebDAV 地址被安全策略拒绝：{exc}", code="invalid_url", status=422) from exc
    except httpx.TimeoutException as exc:
        raise SyncError("上传云端备份超时", code="timeout", status=504) from exc
    except httpx.HTTPError as exc:
        raise SyncError(f"上传云端备份失败：{type(exc).__name__}", code="network_error", status=502) from exc
    if resp.status_code in (401, 403):
        raise SyncError("WebDAV 鉴权失败，无法上传", code="auth_failed", status=400)
    if resp.status_code not in (200, 201, 204):
        raise SyncError(f"上传云端备份失败：HTTP {resp.status_code}", code="upstream_error", status=502)
    now = now_iso()
    settings_service.mark_sync_time(ctx, now)
    return {
        "ok": True, "direction": "upload", "remote_url": url, "size_bytes": len(blob),
        "created_at": manifest.get("created_at"), "synced_at": now,
        "message": f"已加密并上传云端快照（{len(blob) / 1024:.0f} KB）。云端只保存加密文件，不保存明文数据。",
    }


async def download_sync(ctx: Any, passphrase: str | None = None) -> dict[str, Any]:
    cfg = settings_service.get_sync_config(ctx)
    base = _base_url(cfg)
    phrase = _passphrase(ctx, cfg, passphrase)
    remote_path = _clean_remote_path(cfg.get("remote_path", ""))
    url = _join(base, remote_path)
    try:
        resp = await safe_request(ctx, "GET", url, headers=_auth_headers(cfg), timeout=90, max_bytes=backup_service.MAX_BACKUP_BYTES)
    except URLNotAllowed as exc:
        raise SyncError(f"WebDAV 地址被安全策略拒绝：{exc}", code="invalid_url", status=422) from exc
    except httpx.TimeoutException as exc:
        raise SyncError("下载云端备份超时", code="timeout", status=504) from exc
    except httpx.HTTPError as exc:
        raise SyncError(f"下载云端备份失败：{type(exc).__name__}", code="network_error", status=502) from exc
    if resp.status_code == 404:
        raise SyncError("云端尚无备份文件，请先执行“上传本地数据”", code="not_found", status=404)
    if resp.status_code in (401, 403):
        raise SyncError("WebDAV 鉴权失败，无法下载", code="auth_failed", status=400)
    if resp.status_code >= 400:
        raise SyncError(f"下载云端备份失败：HTTP {resp.status_code}", code="upstream_error", status=502)
    try:
        result = backup_service.restore_backup_bytes(ctx, resp.content, phrase, write_safety_backup=True)
    except backup_service.BackupError as exc:
        raise SyncError(f"云端备份无法恢复：{exc}", code=exc.code, status=exc.status) from exc
    now = now_iso()
    settings_service.mark_sync_time(ctx, now)
    result.update({"ok": True, "direction": "download", "synced_at": now, "size_bytes": len(resp.content)})
    return result
