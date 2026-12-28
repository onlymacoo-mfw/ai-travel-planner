"""FastAPI application entrypoint and CLI for the AI Travel Planner backend."""
from __future__ import annotations

import argparse
import asyncio
import logging
import multiprocessing
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .config import APP_NAME, DEFAULT_HOST, DEFAULT_PORT
from .context import AppContext
from .db import now_iso
from .routers import ai, auth, destinations, hiking, knowledge, local_ai as local_ai_router, maps, media, models, public, system, trips, users, weather
from .services import (
    assistant_service, backup_service, budget_service, destination_service, export_service,
    hiking_service, knowledge_service, llm, local_ai, media_service, sync_service, trip_service, user_service,
)

logger = logging.getLogger("atp.main")

DOMAIN_ERRORS = (
    llm.ModelError, destination_service.DestinationError, trip_service.TripError, budget_service.BudgetError,
    knowledge_service.KnowledgeError, media_service.MediaError, assistant_service.AssistantError,
    backup_service.BackupError, sync_service.SyncError, export_service.ExportError, user_service.AuthError,
    local_ai.LocalAIError, hiking_service.HikingError,
)


def _error_payload(code: str, message: str) -> dict[str, Any]:
    return {"detail": {"code": code, "message": message}}


def create_app(
    data_dir: str | Path | None = None,
    static_dir: str | Path | None = None,
    *,
    seed: bool = True,
    http_transport: Any = None,
    port: int | None = None,
    local_ai_transport: Any = None,
    enable_local_ai: bool = True,
) -> FastAPI:
    ctx = AppContext(data_dir=data_dir, static_dir=static_dir, seed=seed, http_transport=http_transport, local_ai_transport=local_ai_transport)
    ctx.started_at = now_iso()
    ctx.port = port
    ctx.local_ai_enabled = bool(enable_local_ai)

    # Built-in local AI gateway is optional: never fail startup when it is not running.
    if enable_local_ai:
        try:
            local_status = asyncio.run(local_ai.sync_builtin_models(ctx, force=True))
            if local_status.get("available"):
                logger.info("Built-in local AI gateway available at %s (%d models)", local_status.get("gateway"), local_status.get("model_count", 0))
            else:
                logger.info("Built-in local AI gateway unavailable: %s", local_status.get("error", ""))
        except Exception as exc:  # pragma: no cover - defensive startup guard
            logger.warning("Local AI auto-detection skipped: %s", exc)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        logger.info("AI Travel Planner %s started (data dir: %s)", __version__, ctx.data_dir)
        try:
            yield
        finally:
            ctx.close()

    app = FastAPI(
        title=APP_NAME, version=__version__, lifespan=lifespan,
        description="AI 智能旅游规划与决策系统后端 API。所有业务接口除公开分享与登录注册外均需 Bearer Token。",
        docs_url="/api/docs", redoc_url=None, openapi_url="/api/openapi.json",
    )
    app.state.ctx = ctx

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"], allow_credentials=False, allow_methods=["*"], allow_headers=["*"],
    )

    @app.middleware("http")
    async def _api_no_store(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    for err_cls in DOMAIN_ERRORS:
        async def _domain_handler(request: Request, exc: Exception) -> JSONResponse:
            status = int(getattr(exc, "status", 400) or 400)
            code = str(getattr(exc, "code", "error"))
            if status >= 500:
                logger.error("Domain error %s: %s", code, exc)
            return JSONResponse(status_code=status, content=_error_payload(code, str(exc)))

        app.add_exception_handler(err_cls, _domain_handler)  # type: ignore[arg-type]

    @app.exception_handler(RequestValidationError)
    async def _validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = exc.errors()
        first = errors[0] if errors else {}
        loc = ".".join(str(x) for x in first.get("loc", []) if x not in ("body", "query", "path"))
        msg = first.get("msg", "参数格式不正确")
        return JSONResponse(status_code=422, content=_error_payload("validation_error", f"请求参数校验失败（{loc}）：{msg}"))

    @app.exception_handler(HTTPException)
    async def _http_handler(request: Request, exc: HTTPException) -> JSONResponse:
        detail = exc.detail
        if isinstance(detail, dict) and "message" in detail:
            content = {"detail": {"code": detail.get("code", "error"), "message": detail.get("message")}}
        else:
            content = {"detail": {"code": "http_error", "message": str(detail)}}
        return JSONResponse(status_code=exc.status_code, content=content, headers=getattr(exc, "headers", None))

    @app.exception_handler(Exception)
    async def _unhandled_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(status_code=500, content=_error_payload("internal_error", "服务器内部错误，请查看日志或稍后重试。"))

    @app.get("/api/health", tags=["系统"])
    def health() -> dict[str, Any]:
        return {"status": "ok", "app": APP_NAME, "version": __version__, "time": now_iso()}

    for router in (auth.router, users.router, models.router, local_ai_router.router, destinations.router, weather.router, maps.router,
                   trips.router, ai.router, knowledge.router, media.router, hiking.router, system.router, public.router):
        app.include_router(router)

    # Uploaded/generated files are served under unguessable UUID file names.
    ctx.uploads_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/uploads", StaticFiles(directory=str(ctx.uploads_dir)), name="uploads")

    static_root: Path | None = ctx.static_dir if ctx.static_dir and (ctx.static_dir / "index.html").is_file() else None
    if static_root is not None:
        assets_dir = static_root / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        async def spa_fallback(full_path: str) -> Any:
            if full_path.startswith("api/") or full_path == "api":
                raise HTTPException(status_code=404, detail={"code": "not_found", "message": "接口不存在"})
            if full_path:
                candidate = (static_root / full_path).resolve()
                if static_root.resolve() in candidate.parents and candidate.is_file():
                    return FileResponse(candidate)
            return FileResponse(static_root / "index.html", headers={"Cache-Control": "no-cache"})
    else:
        @app.get("/", include_in_schema=False)
        async def root_info() -> dict[str, Any]:
            return {
                "app": APP_NAME, "version": __version__, "status": "backend running",
                "message": "前端尚未构建（frontend/dist 不存在）。开发时请运行 Vite，或执行 npm run build。",
                "docs": "/api/docs",
            }

    return app


def main() -> None:
    multiprocessing.freeze_support()
    parser = argparse.ArgumentParser(description="AI Travel Planner backend server")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--data-dir", default=None)
    parser.add_argument("--static-dir", default=None)
    parser.add_argument("--no-seed", action="store_true")
    args = parser.parse_args()

    app = create_app(data_dir=args.data_dir, static_dir=args.static_dir, seed=not args.no_seed, port=args.port)
    import uvicorn

    uvicorn.run(app, host=args.host, port=args.port, log_level="info", access_log=False)


if __name__ == "__main__":
    main()
