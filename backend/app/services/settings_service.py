"""Service configuration (map / weather / search / cloud sync / general)."""
from __future__ import annotations

import copy
import json
import logging
from typing import Any

from ..db import now_iso
from ..security import decrypt_secret, encrypt_secret, mask_secret

logger = logging.getLogger(__name__)

SETTINGS_KEY = "services"

DEFAULT_SERVICES: dict[str, Any] = {
    "map": {
        "provider": "osm",
        "tile_url": "https://tile.openstreetmap.de/{z}/{x}/{y}.png",
        "amap_web_key_enc": "",
        "amap_js_key": "",
        "amap_security_code_enc": "",
    },
    "weather": {"provider": "open-meteo", "amap_weather_key_enc": ""},
    "search": {"provider": "baidu", "tavily_key_enc": "", "serper_key_enc": "", "bocha_key_enc": ""},
    "sync": {
        "enabled": False,
        "webdav_url": "",
        "username": "",
        "auth_value_enc": "",
        "remote_path": "/aitravelplanner/backup.atpsync",
        "last_sync_at": "",
    },
    "general": {"update_feed_url": ""},
}

# (plaintext field accepted from admin UI, encrypted storage field)
SECRET_FIELDS: dict[str, list[tuple[str, str]]] = {
    "map": [("amap_web_key", "amap_web_key_enc"), ("amap_security_code", "amap_security_code_enc")],
    "weather": [("amap_weather_key", "amap_weather_key_enc")],
    "search": [
        ("tavily_key", "tavily_key_enc"),
        ("serper_key", "serper_key_enc"),
        ("bocha_key", "bocha_key_enc"),
    ],
    "sync": [("auth_value", "auth_value_enc")],
}


def _deep_merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def load_raw(ctx: Any) -> dict[str, Any]:
    conn = ctx.db.connect()
    try:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (SETTINGS_KEY,)).fetchone()
    finally:
        conn.close()
    data = copy.deepcopy(DEFAULT_SERVICES)
    if row and row["value"]:
        try:
            stored = json.loads(row["value"])
            if isinstance(stored, dict):
                data = _deep_merge(data, stored)
        except json.JSONDecodeError:
            logger.warning("Corrupt services settings; using defaults")
    return data


def save_raw(ctx: Any, data: dict[str, Any]) -> None:
    conn = ctx.db.connect()
    try:
        conn.execute(
            "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
            (SETTINGS_KEY, json.dumps(data, ensure_ascii=False), now_iso()),
        )
        conn.commit()
    finally:
        conn.close()


def update_services(ctx: Any, patch: dict[str, Any]) -> dict[str, Any]:
    """Apply a partial update. Incoming secret plaintext is encrypted; empty/omitted keeps old."""
    current = load_raw(ctx)
    clean_patch = copy.deepcopy(patch)
    for section, pairs in SECRET_FIELDS.items():
        incoming = clean_patch.get(section)
        if not isinstance(incoming, dict):
            continue
        for plain_key, enc_key in pairs:
            if plain_key in incoming:
                value = incoming.pop(plain_key)
                if value:
                    current[section][enc_key] = encrypt_secret(ctx, str(value).strip())
            if incoming.pop(f"clear_{plain_key}", False):
                current[section][enc_key] = ""
    merged = _deep_merge(current, clean_patch)
    # Encrypted fields can only be changed through the plaintext path above.
    for section, pairs in SECRET_FIELDS.items():
        for _, enc_key in pairs:
            merged[section][enc_key] = current[section].get(enc_key, "")
    # Never allow arbitrary keys outside the known sections.
    merged = {section: merged[section] for section in DEFAULT_SERVICES if section in merged}
    save_raw(ctx, merged)
    return merged


def public_services(ctx: Any) -> dict[str, Any]:
    raw = load_raw(ctx)
    return {
        "map": {
            "provider": raw["map"].get("provider", "osm"),
            "tile_url": raw["map"].get("tile_url", DEFAULT_SERVICES["map"]["tile_url"]),
            "amap_js_key": raw["map"].get("amap_js_key", ""),
            "has_amap_web_key": bool(raw["map"].get("amap_web_key_enc")),
            "has_amap_security_code": bool(raw["map"].get("amap_security_code_enc")),
            "amap_web_key_masked": mask_secret(decrypt_secret(ctx, raw["map"].get("amap_web_key_enc", ""))),
        },
        "weather": {
            "provider": raw["weather"].get("provider", "open-meteo"),
            "has_amap_weather_key": bool(raw["weather"].get("amap_weather_key_enc")),
        },
        "search": {
            "provider": raw["search"].get("provider", "baidu"),
            "has_tavily_key": bool(raw["search"].get("tavily_key_enc")),
            "has_serper_key": bool(raw["search"].get("serper_key_enc")),
            "has_bocha_key": bool(raw["search"].get("bocha_key_enc")),
        },
        "sync": {
            "enabled": bool(raw["sync"].get("enabled")),
            "webdav_url": raw["sync"].get("webdav_url", ""),
            "username": raw["sync"].get("username", ""),
            "remote_path": raw["sync"].get("remote_path", ""),
            "last_sync_at": raw["sync"].get("last_sync_at", ""),
            "has_auth_value": bool(raw["sync"].get("auth_value_enc")),
        },
        "general": {"update_feed_url": raw["general"].get("update_feed_url", "")},
    }


def _get_secret(ctx: Any, section: str, plain_key: str) -> str:
    raw = load_raw(ctx)
    for p_key, enc_key in SECRET_FIELDS.get(section, []):
        if p_key == plain_key:
            return decrypt_secret(ctx, raw.get(section, {}).get(enc_key, ""))
    return ""


def get_map_config(ctx: Any) -> dict[str, Any]:
    raw = load_raw(ctx)
    m = raw["map"]
    return {
        "provider": m.get("provider", "osm"),
        "tile_url": m.get("tile_url", DEFAULT_SERVICES["map"]["tile_url"]),
        "amap_web_key": decrypt_secret(ctx, m.get("amap_web_key_enc", "")),
        "amap_js_key": m.get("amap_js_key", ""),
        "amap_security_code": decrypt_secret(ctx, m.get("amap_security_code_enc", "")),
    }


def get_sync_config(ctx: Any) -> dict[str, Any]:
    raw = load_raw(ctx)["sync"]
    return {
        "enabled": bool(raw.get("enabled")),
        "webdav_url": raw.get("webdav_url", ""),
        "username": raw.get("username", ""),
        "auth_value": decrypt_secret(ctx, raw.get("auth_value_enc", "")),
        "remote_path": raw.get("remote_path", "/aitravelplanner/backup.atpsync"),
        "last_sync_at": raw.get("last_sync_at", ""),
    }


def mark_sync_time(ctx: Any, timestamp: str) -> None:
    raw = load_raw(ctx)
    raw["sync"]["last_sync_at"] = timestamp
    save_raw(ctx, raw)


def get_search_key(ctx: Any, provider: str) -> str:
    field = {"tavily": "tavily_key", "serper": "serper_key", "bocha": "bocha_key"}.get(provider)
    if not field:
        return ""
    return _get_secret(ctx, "search", field)


def get_weather_amap_key(ctx: Any) -> str:
    return _get_secret(ctx, "weather", "amap_weather_key")
