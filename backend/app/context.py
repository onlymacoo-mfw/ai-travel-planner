"""Application context: paths, database, encryption keys, HTTP transport."""
from __future__ import annotations

import logging
import logging.handlers
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet

from .config import default_data_dir, default_static_dir
from .db import Database
from .security import load_or_create_keys


class AppContext:
    def __init__(
        self,
        data_dir: str | Path | None = None,
        static_dir: str | Path | None = None,
        *,
        seed: bool = True,
        http_transport: Any = None,
        local_ai_transport: Any = None,
    ):
        self.data_dir = Path(data_dir).expanduser().resolve() if data_dir else default_data_dir()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.uploads_dir = self.data_dir / "uploads"
        self.logs_dir = self.data_dir / "logs"
        self.backups_dir = self.data_dir / "backups"
        for directory in (self.uploads_dir, self.logs_dir, self.backups_dir):
            directory.mkdir(parents=True, exist_ok=True)

        self.db = Database(self.data_dir / "travel.db")
        self.db.init_schema()

        fernet_key, jwt_secret = load_or_create_keys(self.data_dir)
        self.fernet = Fernet(fernet_key)
        self.jwt_secret = jwt_secret
        self.http_transport = http_transport
        # Optional httpx transport for the fixed built-in local AI gateway (tests inject a mock).
        self.local_ai_transport = local_ai_transport
        self.local_ai_enabled = True
        self._local_ai_health_cache: tuple[float, dict[str, Any]] | None = None

        if static_dir:
            self.static_dir: Path | None = Path(static_dir).expanduser().resolve()
        else:
            self.static_dir = default_static_dir()

        self._configure_logging()

        if seed:
            from .seed_loader import seed_destinations

            seed_destinations(self.db)

    def close(self) -> None:
        """Release file handlers (needed on Windows before deleting temp dirs)."""
        root = logging.getLogger()
        for handler in list(root.handlers):
            if getattr(handler, "_atp_handler", False):
                root.removeHandler(handler)
                try:
                    handler.close()
                except Exception:
                    pass

    def _configure_logging(self) -> None:
        root = logging.getLogger()
        for handler in list(root.handlers):
            if getattr(handler, "_atp_handler", False):
                root.removeHandler(handler)
                try:
                    handler.close()
                except Exception:
                    pass
        handler = logging.handlers.RotatingFileHandler(
            self.logs_dir / "app.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8"
        )
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        handler._atp_handler = True  # type: ignore[attr-defined]
        root.addHandler(handler)
        root.setLevel(logging.INFO)
