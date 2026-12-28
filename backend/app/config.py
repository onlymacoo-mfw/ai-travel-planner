"""Application-wide constants and path helpers."""
from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "AI 智能旅游规划"
APP_NAME_EN = "AI Travel Planner"
APP_VERSION = "1.0.0"
DEFAULT_PORT = 8765
DEFAULT_HOST = "0.0.0.0"


def default_data_dir() -> Path:
    """Runtime data directory. Packaged desktop app passes an explicit directory."""
    env = os.environ.get("ATP_DATA_DIR")
    if env:
        return Path(env).expanduser().resolve()
    # backend/app/config.py -> backend/app -> backend -> project/data
    return (Path(__file__).resolve().parent.parent.parent / "data").resolve()


def default_static_dir() -> Path | None:
    env = os.environ.get("ATP_STATIC_DIR")
    if env:
        p = Path(env).expanduser().resolve()
        return p if p.exists() else None
    candidate = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
    return candidate if candidate.exists() else None
