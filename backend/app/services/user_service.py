"""User registration, authentication and admin user management."""
from __future__ import annotations

import re
from typing import Any

from .. import __version__
from ..db import now_iso
from ..security import create_access_token, hash_password, verify_password

USERNAME_RE = re.compile(r"^[A-Za-z0-9_\u4e00-\u9fff-]{2,32}$")


class AuthError(RuntimeError):
    def __init__(self, message: str, *, code: str = "auth_error", status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


def public_user(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"], "username": row["username"], "display_name": row["display_name"] or row["username"],
        "role": row["role"], "is_active": bool(row["is_active"]), "created_at": row["created_at"],
    }


def _get_user_row(ctx: Any, user_id: int) -> dict[str, Any] | None:
    conn = ctx.db.connect()
    try:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    finally:
        conn.close()
    return dict(row) if row else None


def setup_status(ctx: Any) -> dict[str, Any]:
    conn = ctx.db.connect()
    try:
        count = int(conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"])
    finally:
        conn.close()
    return {"has_users": count > 0, "user_count": count, "app_version": __version__, "allow_registration": True}


def register(ctx: Any, payload: dict[str, Any]) -> dict[str, Any]:
    username = str(payload.get("username") or "").strip()
    password = str(payload.get("password") or "")
    display_name = str(payload.get("display_name") or "").strip()[:40] or username
    if not USERNAME_RE.match(username):
        raise AuthError("用户名需为 2-32 位中文、字母、数字、下划线或连字符", code="invalid_username", status=422)
    if len(password) < 8:
        raise AuthError("密码至少 8 位，建议包含字母与数字", code="weak_password", status=422)
    if len(password) > 128:
        raise AuthError("密码过长", code="invalid_password", status=422)
    now = now_iso()
    conn = ctx.db.connect()
    try:
        exists = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
        if exists:
            raise AuthError("用户名已被使用", code="username_taken", status=409)
        count = int(conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"])
        role = "admin" if count == 0 else "member"
        cur = conn.execute(
            "INSERT INTO users (username, password_hash, display_name, role, is_active, created_at) VALUES (?, ?, ?, ?, 1, ?)",
            (username, hash_password(password), display_name, role, now),
        )
        user_id = int(cur.lastrowid)
        conn.execute(
            "INSERT OR IGNORE INTO user_preferences (user_id, likes, dislikes, pace, dietary, notes, updated_at) VALUES (?, '[]', '[]', 'moderate', '', '', ?)",
            (user_id, now),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    finally:
        conn.close()
    user = public_user(row)
    return {"token": create_access_token(ctx, row), "user": user}


def login(ctx: Any, payload: dict[str, Any]) -> dict[str, Any]:
    username = str(payload.get("username") or "").strip()
    password = str(payload.get("password") or "")
    conn = ctx.db.connect()
    try:
        row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    finally:
        conn.close()
    if not row or not verify_password(password, row["password_hash"]):
        raise AuthError("用户名或密码错误", code="invalid_credentials", status=401)
    if not row["is_active"]:
        raise AuthError("该账号已被管理员停用", code="account_disabled", status=403)
    return {"token": create_access_token(ctx, row), "user": public_user(row)}


def get_user(ctx: Any, user_id: int) -> dict[str, Any] | None:
    row = _get_user_row(ctx, user_id)
    return public_user(row) if row else None


def update_profile(ctx: Any, user_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    row = _get_user_row(ctx, user_id)
    if not row:
        raise AuthError("用户不存在", code="not_found", status=404)
    display_name = str(payload.get("display_name", row["display_name"]) or row["username"]).strip()[:40]
    conn = ctx.db.connect()
    try:
        conn.execute("UPDATE users SET display_name = ? WHERE id = ?", (display_name, user_id))
        conn.commit()
    finally:
        conn.close()
    return get_user(ctx, user_id) or {}


def change_password(ctx: Any, user_id: int, payload: dict[str, Any]) -> None:
    row = _get_user_row(ctx, user_id)
    if not row:
        raise AuthError("用户不存在", code="not_found", status=404)
    old = str(payload.get("old_password") or "")
    new = str(payload.get("new_password") or "")
    if not verify_password(old, row["password_hash"]):
        raise AuthError("原密码不正确", code="invalid_credentials", status=400)
    if len(new) < 8:
        raise AuthError("新密码至少 8 位", code="weak_password", status=422)
    conn = ctx.db.connect()
    try:
        conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(new), user_id))
        conn.commit()
    finally:
        conn.close()


def list_users(ctx: Any) -> list[dict[str, Any]]:
    conn = ctx.db.connect()
    try:
        rows = conn.execute("SELECT * FROM users ORDER BY id ASC").fetchall()
    finally:
        conn.close()
    return [public_user(r) for r in rows]


def update_user(ctx: Any, actor_id: int, target_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    row = _get_user_row(ctx, target_id)
    if not row:
        raise AuthError("用户不存在", code="not_found", status=404)
    role = payload.get("role", row["role"])
    if role not in ("admin", "member"):
        role = row["role"]
    is_active = int(bool(payload.get("is_active", row["is_active"])))
    display_name = str(payload.get("display_name", row["display_name"]) or row["username"]).strip()[:40]
    conn = ctx.db.connect()
    try:
        if row["role"] == "admin" and (role != "admin" or not is_active):
            admins = int(conn.execute("SELECT COUNT(*) AS c FROM users WHERE role = 'admin' AND is_active = 1").fetchone()["c"])
            if admins <= 1:
                raise AuthError("不能停用或降级最后一个管理员账号", code="last_admin", status=422)
        if target_id == actor_id and (role != "admin" or not is_active):
            raise AuthError("不能停用或降级当前登录的管理员账号", code="self_lockout", status=422)
        conn.execute("UPDATE users SET role = ?, is_active = ?, display_name = ? WHERE id = ?", (role, is_active, display_name, target_id))
        conn.commit()
    finally:
        conn.close()
    return get_user(ctx, target_id) or {}
