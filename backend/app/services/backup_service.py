"""Encrypted local backup and restore (database + uploads + encryption key)."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
import os
import re
import shutil
import sqlite3
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from ..config import APP_VERSION
from ..db import now_iso
from ..security import load_or_create_keys

logger = logging.getLogger(__name__)

BACKUP_MAGIC = b"ATPBACK1\n"
MAX_BACKUP_BYTES = 260 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 500 * 1024 * 1024
BACKUP_NAME_RE = re.compile(r"^atp-backup-\d{8}-\d{6}(?:-\d+)?\.atpbak$")


class BackupError(RuntimeError):
    def __init__(self, message: str, *, code: str = "backup_error", status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


def _derive_key(passphrase: str, salt: bytes) -> bytes:
    raw = hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), salt, 600_000, dklen=32)
    return base64.urlsafe_b64encode(raw)


def _snapshot_db(ctx: Any, dest_path: Path) -> None:
    src = sqlite3.connect(str(ctx.db.path), timeout=20)
    dst = sqlite3.connect(str(dest_path))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


def create_backup_bytes(ctx: Any, passphrase: str) -> tuple[bytes, dict[str, Any]]:
    if not passphrase or len(passphrase) < 6:
        raise BackupError("请设置至少 6 位的备份加密口令；口令用于加密整个备份，遗失后无法恢复。", code="weak_passphrase", status=422)
    manifest_core: dict[str, Any] = {"kind": "atp-backup", "app_version": APP_VERSION, "created_at": now_iso(), "db": "travel.db"}
    buf = io.BytesIO()
    with tempfile.TemporaryDirectory(prefix="atp_backup_") as tmp:
        tmp_path = Path(tmp)
        db_copy = tmp_path / "travel.db"
        _snapshot_db(ctx, db_copy)
        file_count = 0
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            zf.write(db_copy, "travel.db")
            file_count += 1
            key_path = ctx.data_dir / "secret.key"
            if key_path.is_file():
                zf.write(key_path, "secret.key")
                file_count += 1
            if ctx.uploads_dir.is_dir():
                for path in ctx.uploads_dir.rglob("*"):
                    if path.is_file():
                        arc = "uploads/" + path.relative_to(ctx.uploads_dir).as_posix()
                        zf.write(path, arc)
                        file_count += 1
            manifest_core["file_count"] = file_count
            zf.writestr("manifest.json", json.dumps(manifest_core, ensure_ascii=False))
    salt = os.urandom(16)
    token = Fernet(_derive_key(passphrase, salt)).encrypt(buf.getvalue())
    blob = BACKUP_MAGIC + salt + token
    manifest_core["size_bytes"] = len(blob)
    return blob, manifest_core


def decrypt_backup_bytes(ctx: Any, blob: bytes, passphrase: str) -> tuple[bytes, dict[str, Any]]:
    if not blob or not blob.startswith(BACKUP_MAGIC):
        raise BackupError("备份文件格式不正确", code="invalid_backup", status=422)
    if len(blob) > MAX_BACKUP_BYTES:
        raise BackupError("备份文件过大", code="file_too_large", status=413)
    if not passphrase:
        raise BackupError("请输入备份口令", code="missing_passphrase", status=422)
    salt = blob[len(BACKUP_MAGIC): len(BACKUP_MAGIC) + 16]
    token = blob[len(BACKUP_MAGIC) + 16:]
    try:
        zip_bytes = Fernet(_derive_key(passphrase, salt)).decrypt(token)
    except InvalidToken as exc:
        raise BackupError("口令错误或备份文件已损坏", code="invalid_passphrase", status=400) from exc
    try:
        zf = zipfile.ZipFile(io.BytesIO(zip_bytes))
    except zipfile.BadZipFile as exc:
        raise BackupError("备份内容损坏", code="invalid_backup", status=422) from exc
    with zf:
        total = sum(info.file_size for info in zf.infolist())
        if total > MAX_UNCOMPRESSED_BYTES:
            raise BackupError("备份解压后体积超出上限", code="file_too_large", status=413)
        manifest = {}
        if "manifest.json" in zf.namelist():
            try:
                manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                manifest = {}
        if manifest.get("kind") != "atp-backup":
            raise BackupError("不是有效的 AI 旅行规划备份文件", code="invalid_backup", status=422)
        if "travel.db" not in zf.namelist():
            raise BackupError("备份中缺少数据库文件", code="invalid_backup", status=422)
        for info in zf.infolist():
            name = info.filename
            if name.startswith("/") or ".." in Path(name).parts or "\\" in name:
                raise BackupError("备份中包含不安全的文件路径，已拒绝恢复", code="unsafe_backup", status=422)
            if not (name in ("travel.db", "secret.key", "manifest.json") or name.startswith("uploads/")):
                raise BackupError(f"备份中包含未预期的文件：{name}", code="unsafe_backup", status=422)
        return zip_bytes, manifest


def _validate_sqlite(path: Path) -> None:
    try:
        conn = sqlite3.connect(str(path))
        try:
            quick = conn.execute("PRAGMA quick_check").fetchone()
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()}
        finally:
            conn.close()
    except sqlite3.DatabaseError as exc:
        raise BackupError("备份中的数据库文件无法读取", code="invalid_backup", status=422) from exc
    if not quick or str(quick[0]).lower() != "ok" or not {"users", "trips", "plans", "destinations"}.issubset(tables):
        raise BackupError("备份中的数据库结构不完整或已损坏", code="invalid_backup", status=422)


def restore_backup_bytes(ctx: Any, blob: bytes, passphrase: str, *, write_safety_backup: bool = True) -> dict[str, Any]:
    zip_bytes, manifest = decrypt_backup_bytes(ctx, blob, passphrase)
    safety_name = None
    if write_safety_backup:
        try:
            current_blob, _ = create_backup_bytes(ctx, passphrase)
            safety_name = _write_local_backup(ctx, current_blob)
        except BackupError:
            safety_name = None
    with tempfile.TemporaryDirectory(prefix="atp_restore_") as tmp:
        tmp_path = Path(tmp)
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            zf.extractall(tmp_path)
        new_db = tmp_path / "travel.db"
        _validate_sqlite(new_db)
        # Replace database after removing any WAL/SHM sidecar files.
        for suffix in ("-wal", "-shm"):
            sidecar = Path(str(ctx.db.path) + suffix)
            if sidecar.exists():
                try:
                    sidecar.unlink()
                except OSError:
                    pass
        if ctx.db.path.exists():
            try:
                ctx.db.path.unlink()
            except OSError as exc:
                raise BackupError(f"无法替换当前数据库（可能被占用）：{exc}", code="restore_failed", status=500) from exc
        shutil.copy2(new_db, ctx.db.path)
        # Merge restored uploads.
        src_uploads = tmp_path / "uploads"
        if src_uploads.is_dir():
            for path in src_uploads.rglob("*"):
                if path.is_file():
                    rel = path.relative_to(src_uploads)
                    target = (ctx.uploads_dir / rel).resolve()
                    uploads_root = ctx.uploads_dir.resolve()
                    if uploads_root not in target.parents:
                        raise BackupError("上传文件恢复路径越界", code="unsafe_backup", status=422)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(path, target)
        # Restore encryption key if included, then reload in-memory keys.
        restored_key = tmp_path / "secret.key"
        if restored_key.is_file() and restored_key.stat().st_size > 20:
            shutil.copy2(restored_key, ctx.data_dir / "secret.key")
            fernet_key, jwt_secret = load_or_create_keys(ctx.data_dir)
            ctx.fernet = Fernet(fernet_key)
            ctx.jwt_secret = jwt_secret
        ctx.db.init_schema()
    return {
        "restored": True, "created_at": manifest.get("created_at"), "app_version": manifest.get("app_version"),
        "file_count": manifest.get("file_count"), "safety_backup": safety_name,
        "note": "恢复完成。若备份来自其他设备，原有登录状态会失效，请重新登录。",
    }


def _write_local_backup(ctx: Any, blob: bytes) -> str:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    candidate = f"atp-backup-{stamp}.atpbak"
    counter = 1
    while (ctx.backups_dir / candidate).exists():
        counter += 1
        candidate = f"atp-backup-{stamp}-{counter}.atpbak"
    target = ctx.backups_dir / candidate
    target.write_bytes(blob)
    try:
        os.chmod(target, 0o600)
    except OSError:
        pass
    return candidate


def create_local_backup(ctx: Any, passphrase: str) -> dict[str, Any]:
    blob, manifest = create_backup_bytes(ctx, passphrase)
    name = _write_local_backup(ctx, blob)
    return {"filename": name, "size_bytes": len(blob), "created_at": manifest.get("created_at"), "file_count": manifest.get("file_count")}


def list_local_backups(ctx: Any) -> list[dict[str, Any]]:
    items = []
    for path in sorted(ctx.backups_dir.glob("*.atpbak"), key=lambda p: p.stat().st_mtime, reverse=True):
        if BACKUP_NAME_RE.match(path.name):
            st = path.stat()
            items.append({"filename": path.name, "size_bytes": st.st_size, "modified_at": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds")})
    return items


def read_local_backup(ctx: Any, filename: str) -> bytes:
    if not BACKUP_NAME_RE.match(filename):
        raise BackupError("备份文件名无效", code="validation_error", status=422)
    target = (ctx.backups_dir / filename).resolve()
    if ctx.backups_dir.resolve() not in target.parents or not target.is_file():
        raise BackupError("备份文件不存在", code="not_found", status=404)
    return target.read_bytes()


def delete_local_backup(ctx: Any, filename: str) -> None:
    if not BACKUP_NAME_RE.match(filename):
        raise BackupError("备份文件名无效", code="validation_error", status=422)
    target = (ctx.backups_dir / filename).resolve()
    if ctx.backups_dir.resolve() not in target.parents or not target.is_file():
        raise BackupError("备份文件不存在", code="not_found", status=404)
    target.unlink()
