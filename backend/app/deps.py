"""FastAPI dependencies."""
from __future__ import annotations

from typing import Any

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .security import decode_access_token

bearer_scheme = HTTPBearer(auto_error=False)


def get_ctx(request: Request) -> Any:
    return request.app.state.ctx


def _unauthorized(message: str = "请先登录") -> HTTPException:
    return HTTPException(status_code=401, detail={"code": "unauthorized", "message": message})


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    ctx: Any = Depends(get_ctx),
) -> dict[str, Any]:
    if credentials is None or not credentials.credentials:
        raise _unauthorized()
    payload = decode_access_token(ctx, credentials.credentials)
    if not payload:
        raise _unauthorized("登录已过期，请重新登录")
    conn = ctx.db.connect()
    try:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (payload.get("sub"),)).fetchone()
    finally:
        conn.close()
    if not row or not row["is_active"]:
        raise _unauthorized("账号不存在或已停用")
    return dict(row)


def require_admin(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail={"code": "forbidden", "message": "该操作仅管理员可执行"})
    return user
