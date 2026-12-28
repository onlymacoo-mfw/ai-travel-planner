"""Cloud/Web-only entrypoint for AI Travel Planner (runs behind Nginx + HTTPS).

Differences from the desktop CLI (`python -m app.main`):
- binds to 127.0.0.1 by default (Nginx terminates HTTPS and proxies to this port);
- built-in local AI gateway detection is disabled by default on servers
  (set ATP_ENABLE_LOCAL_AI=1 when the server really has local model weights);
- when ATP_PUBLIC_URL is set (e.g. https://<SERVER_IP>), the "mobile access / QR" address
  reported by /api/system/network uses that public URL instead of a private LAN IP.
"""
from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlsplit

import uvicorn

from app.main import create_app

BASE_DIR = Path(__file__).resolve().parent  # .../backend
PROJECT_DIR = BASE_DIR.parent  # .../ai-travel-planner


def _env_flag(name: str, default: str = "0") -> bool:
    return os.environ.get(name, default).strip().lower() not in ("0", "false", "no", "off", "")


def _install_public_url_override(public_url: str) -> None:
    from app.routers import system as system_router

    parts = urlsplit(public_url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return
    try:
        public_port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError:
        public_port = 443 if parts.scheme == "https" else 80
    original = system_router._network_payload

    def patched(ctx, request):
        data = original(ctx, request)
        data["port"] = public_port
        data["lan_ips"] = []
        data["lan_urls"] = [public_url]
        data["primary_lan_url"] = public_url
        data["localhost_url"] = public_url
        data["mobile_hint"] = (
            "云端 Web 版：用手机扫描二维码或直接打开此地址，登录同一账号即可查看、创建和修改行程"
            "（自签证书首次访问需在浏览器选择继续访问）。"
        )
        return data

    system_router._network_payload = patched


def main() -> None:
    host = os.environ.get("ATP_HOST", "127.0.0.1")
    port = int(os.environ.get("ATP_PORT", "8765"))
    data_dir = os.environ.get("ATP_DATA_DIR", "/var/lib/ai-travel-planner")
    static_dir = Path(os.environ.get("ATP_STATIC_DIR", str(PROJECT_DIR / "frontend")))
    enable_local_ai = _env_flag("ATP_ENABLE_LOCAL_AI", "0")

    public_url = os.environ.get("ATP_PUBLIC_URL", "").strip().rstrip("/")
    if public_url:
        _install_public_url_override(public_url)

    application = create_app(
        data_dir=data_dir,
        static_dir=str(static_dir),
        seed=True,
        port=port,
        enable_local_ai=enable_local_ai,
    )
    uvicorn.run(
        application,
        host=host,
        port=port,
        log_level="info",
        access_log=False,
        proxy_headers=True,
        forwarded_allow_ips="127.0.0.1",
    )


if __name__ == "__main__":
    main()
