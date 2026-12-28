"""Load curated destination seed data into SQLite."""
from __future__ import annotations

import json
import logging

from .db import Database, now_iso
from .seed import CITIES

logger = logging.getLogger(__name__)


def seed_destinations(db: Database) -> None:
    now = now_iso()
    with db.tx() as conn:
        existing = {
            row["name"] for row in conn.execute("SELECT name FROM destinations WHERE is_seed = 1").fetchall()
        }
        for city in CITIES:
            if city["name"] in existing:
                continue
            cur = conn.execute(
                """
                INSERT INTO destinations
                (name, province, country, description, history_culture, best_season, transport_overview,
                 tips, lat, lon, is_seed, source_name, source_url, credibility, last_verified_at,
                 created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?)
                """,
                (
                    city["name"], city["province"], city["country"], city["description"],
                    city["history_culture"], city["best_season"], city["transport_overview"],
                    city["tips"], city["lat"], city["lon"], city["source_name"], city["source_url"],
                    city["credibility"], city["last_verified_at"], now, now,
                ),
            )
            dest_id = int(cur.lastrowid)
            for p in city["pois"]:
                conn.execute(
                    """
                    INSERT INTO pois
                    (destination_id, name, category, address, lat, lon, open_hours, ticket_price,
                     ticket_cost, booking_required, booking_note, transport, recommended_minutes,
                     suitable_for, highlights, issues, source_name, source_url, source_tier, credibility,
                     last_verified_at, indoor, crowd_level, tags, scores, closed_weekday, best_time,
                     is_seed, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                    """,
                    (
                        dest_id, p["name"], p["category"], p["address"], p["lat"], p["lon"],
                        p["open_hours"], p["ticket_price"], p["ticket_cost"], int(p["booking_required"]),
                        p["booking_note"], p["transport"], p["recommended_minutes"],
                        json.dumps(p["suitable_for"], ensure_ascii=False), p["highlights"], p["issues"],
                        p["source_name"], p["source_url"], p["source_tier"], p["credibility"],
                        p["last_verified_at"], int(p["indoor"]), p["crowd_level"],
                        json.dumps(p["tags"], ensure_ascii=False),
                        json.dumps(p["scores"], ensure_ascii=False),
                        p["closed_weekday"], p["best_time"], now,
                    ),
                )
            for f in city["foods"]:
                conn.execute(
                    """
                    INSERT INTO foods
                    (destination_id, name, kind, area, lat, lon, description, price_range, avg_cost,
                     source_name, source_url, source_tier, credibility, last_verified_at, is_seed)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                    """,
                    (
                        dest_id, f["name"], f["kind"], f["area"], f["lat"], f["lon"], f["description"],
                        f["price_range"], f["avg_cost"], f["source_name"], f["source_url"],
                        f["source_tier"], f["credibility"], f["last_verified_at"],
                    ),
                )
            for s in city["stay_areas"]:
                conn.execute(
                    """
                    INSERT INTO stay_areas
                    (destination_id, name, reason, price_level, avg_price, lat, lon, tags, is_seed)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)
                    """,
                    (
                        dest_id, s["name"], s["reason"], s["price_level"], s["avg_price"],
                        s["lat"], s["lon"], json.dumps(s["tags"], ensure_ascii=False),
                    ),
                )
            logger.info("Seeded destination %s with %d POIs", city["name"], len(city["pois"]))
    try:
        from .services.hiking_service import seed_hiking_routes

        seed_hiking_routes(db)
    except Exception as exc:  # pragma: no cover - hiking seed must never block app startup
        logger.warning("Hiking route seed skipped: %s", exc)
