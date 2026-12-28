"""SQLite access layer.

All SQL in this project is written as constant statements with ``?`` placeholders;
external values are always passed as bound parameters, never interpolated.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    display_name TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL DEFAULT 'member',
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS models (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    provider TEXT NOT NULL DEFAULT 'custom',
    base_url TEXT NOT NULL,
    api_key_enc TEXT NOT NULL DEFAULT '',
    model_id TEXT NOT NULL,
    model_type TEXT NOT NULL DEFAULT 'chat',
    functions TEXT NOT NULL DEFAULT '[]',
    params TEXT NOT NULL DEFAULT '{}',
    enabled INTEGER NOT NULL DEFAULT 1,
    is_default INTEGER NOT NULL DEFAULT 0,
    priority INTEGER NOT NULL DEFAULT 100,
    last_test_status TEXT,
    last_test_at TEXT,
    last_test_message TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS function_routes (
    function_name TEXT PRIMARY KEY,
    model_id INTEGER,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS destinations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    province TEXT NOT NULL DEFAULT '',
    country TEXT NOT NULL DEFAULT '中国',
    description TEXT NOT NULL DEFAULT '',
    history_culture TEXT NOT NULL DEFAULT '',
    best_season TEXT NOT NULL DEFAULT '',
    transport_overview TEXT NOT NULL DEFAULT '',
    tips TEXT NOT NULL DEFAULT '',
    lat REAL,
    lon REAL,
    is_seed INTEGER NOT NULL DEFAULT 0,
    source_name TEXT NOT NULL DEFAULT '',
    source_url TEXT NOT NULL DEFAULT '',
    credibility TEXT NOT NULL DEFAULT '待核实',
    last_verified_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pois (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    destination_id INTEGER NOT NULL REFERENCES destinations(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '',
    address TEXT NOT NULL DEFAULT '',
    lat REAL,
    lon REAL,
    open_hours TEXT NOT NULL DEFAULT '以官方公示为准',
    ticket_price TEXT NOT NULL DEFAULT '以官方公示为准',
    ticket_cost REAL NOT NULL DEFAULT 0,
    booking_required INTEGER NOT NULL DEFAULT 0,
    booking_note TEXT NOT NULL DEFAULT '',
    transport TEXT NOT NULL DEFAULT '',
    recommended_minutes INTEGER NOT NULL DEFAULT 120,
    suitable_for TEXT NOT NULL DEFAULT '[]',
    highlights TEXT NOT NULL DEFAULT '',
    issues TEXT NOT NULL DEFAULT '',
    source_name TEXT NOT NULL DEFAULT '',
    source_url TEXT NOT NULL DEFAULT '',
    source_tier INTEGER NOT NULL DEFAULT 2,
    credibility TEXT NOT NULL DEFAULT '待核实',
    last_verified_at TEXT,
    indoor INTEGER NOT NULL DEFAULT 0,
    crowd_level INTEGER NOT NULL DEFAULT 3,
    tags TEXT NOT NULL DEFAULT '[]',
    scores TEXT NOT NULL DEFAULT '{}',
    closed_weekday INTEGER,
    best_time TEXT NOT NULL DEFAULT 'any',
    is_seed INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_pois_destination ON pois(destination_id);

CREATE TABLE IF NOT EXISTS foods (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    destination_id INTEGER NOT NULL REFERENCES destinations(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT '',
    area TEXT NOT NULL DEFAULT '',
    lat REAL,
    lon REAL,
    description TEXT NOT NULL DEFAULT '',
    price_range TEXT NOT NULL DEFAULT '',
    avg_cost REAL NOT NULL DEFAULT 50,
    source_name TEXT NOT NULL DEFAULT '',
    source_url TEXT NOT NULL DEFAULT '',
    source_tier INTEGER NOT NULL DEFAULT 2,
    credibility TEXT NOT NULL DEFAULT '待核实',
    last_verified_at TEXT,
    is_seed INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_foods_destination ON foods(destination_id);

CREATE TABLE IF NOT EXISTS stay_areas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    destination_id INTEGER NOT NULL REFERENCES destinations(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    price_level INTEGER NOT NULL DEFAULT 2,
    avg_price REAL NOT NULL DEFAULT 350,
    lat REAL,
    lon REAL,
    tags TEXT NOT NULL DEFAULT '[]',
    is_seed INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS research_reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    destination_id INTEGER NOT NULL REFERENCES destinations(id) ON DELETE CASCADE,
    query TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    sections TEXT NOT NULL DEFAULT '[]',
    sources TEXT NOT NULL DEFAULT '[]',
    engine TEXT NOT NULL DEFAULT '',
    created_by INTEGER,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_research_destination ON research_reports(destination_id);

CREATE TABLE IF NOT EXISTS trips (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    destination_id INTEGER REFERENCES destinations(id) ON DELETE SET NULL,
    destination_name TEXT NOT NULL,
    start_date TEXT,
    days INTEGER NOT NULL DEFAULT 3,
    travelers TEXT NOT NULL DEFAULT '{}',
    constraints TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'planning',
    selected_plan_id INTEGER,
    cover_image TEXT,
    share_token TEXT UNIQUE,
    share_enabled INTEGER NOT NULL DEFAULT 0,
    source TEXT NOT NULL DEFAULT 'ai',
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_trips_owner ON trips(owner_id);

CREATE TABLE IF NOT EXISTS plans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trip_id INTEGER NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    code TEXT NOT NULL,
    name TEXT NOT NULL,
    style TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    highlights TEXT NOT NULL DEFAULT '[]',
    analysis TEXT NOT NULL DEFAULT '{}',
    itinerary TEXT NOT NULL DEFAULT '{"days":[]}',
    budget TEXT NOT NULL DEFAULT '{}',
    accommodation TEXT NOT NULL DEFAULT '{}',
    notes TEXT NOT NULL DEFAULT '[]',
    alternatives TEXT NOT NULL DEFAULT '[]',
    total_score REAL NOT NULL DEFAULT 0,
    ai_enhanced INTEGER NOT NULL DEFAULT 0,
    ai_model TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_plans_trip ON plans(trip_id);

CREATE TABLE IF NOT EXISTS trip_members (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trip_id INTEGER NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role TEXT NOT NULL DEFAULT 'viewer',
    created_at TEXT NOT NULL,
    UNIQUE(trip_id, user_id)
);

CREATE TABLE IF NOT EXISTS expenses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trip_id INTEGER NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    plan_id INTEGER REFERENCES plans(id) ON DELETE SET NULL,
    category TEXT NOT NULL,
    title TEXT NOT NULL,
    amount REAL NOT NULL,
    payer TEXT NOT NULL DEFAULT '',
    participants TEXT NOT NULL DEFAULT '[]',
    note TEXT NOT NULL DEFAULT '',
    spent_at TEXT NOT NULL,
    created_by INTEGER,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_expenses_trip ON expenses(trip_id);

CREATE TABLE IF NOT EXISTS knowledge_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    type TEXT NOT NULL DEFAULT 'note',
    title TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    destination TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '[]',
    rating REAL,
    metadata TEXT NOT NULL DEFAULT '{}',
    image_path TEXT,
    embedding TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_knowledge_user ON knowledge_items(user_id);

CREATE TABLE IF NOT EXISTS user_preferences (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    likes TEXT NOT NULL DEFAULT '[]',
    dislikes TEXT NOT NULL DEFAULT '[]',
    pace TEXT NOT NULL DEFAULT 'moderate',
    dietary TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS assistant_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    trip_id INTEGER REFERENCES trips(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    actions TEXT NOT NULL DEFAULT '[]',
    model TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_assistant_user ON assistant_messages(user_id, trip_id);

CREATE TABLE IF NOT EXISTS media_assets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    trip_id INTEGER REFERENCES trips(id) ON DELETE SET NULL,
    prompt TEXT NOT NULL,
    style TEXT NOT NULL DEFAULT '',
    ratio TEXT NOT NULL DEFAULT '1:1',
    file_path TEXT NOT NULL,
    provider_model TEXT NOT NULL DEFAULT '',
    revised_prompt TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS plugins_state (
    plugin_id TEXT PRIMARY KEY,
    enabled INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);

-- Cached embeddings from the built-in local BGE model (separate from the 192-d hash fallback
-- stored in knowledge_items.embedding, so existing databases need no destructive migration).
CREATE TABLE IF NOT EXISTS knowledge_local_embeddings (
    item_id INTEGER PRIMARY KEY REFERENCES knowledge_items(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL,
    model TEXT NOT NULL,
    dim INTEGER NOT NULL,
    content_hash TEXT NOT NULL,
    embedding TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_kle_user ON knowledge_local_embeddings(user_id);

-- Built-in hiking routes (trail geometry + offline waypoints/elevation profile; source: OpenStreetMap ODbL).
CREATE TABLE IF NOT EXISTS hiking_routes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    name_en TEXT NOT NULL DEFAULT '',
    region TEXT NOT NULL DEFAULT '',
    province TEXT NOT NULL DEFAULT '',
    city TEXT NOT NULL DEFAULT '',
    nearby_destination TEXT NOT NULL DEFAULT '',
    distance_km REAL NOT NULL DEFAULT 0,
    elevation_gain_m INTEGER,
    duration_hours REAL NOT NULL DEFAULT 0,
    suggested_days INTEGER NOT NULL DEFAULT 1,
    duration_note TEXT NOT NULL DEFAULT '',
    difficulty TEXT NOT NULL DEFAULT 'moderate',
    rating REAL NOT NULL DEFAULT 0,
    popularity INTEGER NOT NULL DEFAULT 0,
    rating_source TEXT NOT NULL DEFAULT '',
    best_season TEXT NOT NULL DEFAULT '',
    highlights TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    tips TEXT NOT NULL DEFAULT '',
    warnings TEXT NOT NULL DEFAULT '',
    access TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '[]',
    is_loop INTEGER NOT NULL DEFAULT 0,
    waypoints TEXT NOT NULL DEFAULT '[]',
    segments TEXT NOT NULL DEFAULT '[]',
    elevation_profile TEXT NOT NULL DEFAULT '[]',
    osm_id INTEGER,
    source_name TEXT NOT NULL DEFAULT '',
    source_url TEXT NOT NULL DEFAULT '',
    source_license TEXT NOT NULL DEFAULT '',
    is_seed INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_hiking_region ON hiking_routes(region);
CREATE INDEX IF NOT EXISTS idx_hiking_province ON hiking_routes(province);
CREATE INDEX IF NOT EXISTS idx_hiking_rating ON hiking_routes(rating DESC, popularity DESC);
"""


class Database:
    """Thin connection manager. Callers execute constant SQL with bound params."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), timeout=20)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        return conn

    def init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        conn = self.connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
