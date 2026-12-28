"""Helpers used by the curated destination seed files.

Seed records are compiled from public information and are deliberately marked as
requiring pre-trip verification for volatile fields (hours, prices, booking rules).
"""
from __future__ import annotations

from typing import Any

VERIFIED_AT = "2026-12-20"
SEED_CREDIBILITY = "中（公开资料整理，出发前请复核）"


def P(
    name: str,
    category: str,
    address: str,
    lat: float,
    lon: float,
    hours: str,
    ticket: str,
    cost: float,
    mins: int,
    tags: list[str],
    scores: list[int],
    highlights: str,
    issues: str = "",
    *,
    booking: bool = False,
    book_note: str = "",
    transport: str = "",
    indoor: bool = False,
    crowd: int = 3,
    best: str = "any",
    closed: int | None = None,
    suitable: list[str] | None = None,
    src: tuple[str, str] | None = None,
) -> dict[str, Any]:
    return {
        "name": name,
        "category": category,
        "address": address,
        "lat": lat,
        "lon": lon,
        "open_hours": hours,
        "ticket_price": ticket,
        "ticket_cost": cost,
        "recommended_minutes": mins,
        "tags": tags,
        "scores": {"classic": scores[0], "local": scores[1], "relax": scores[2]},
        "highlights": highlights,
        "issues": issues,
        "booking_required": booking,
        "booking_note": book_note,
        "transport": transport or "市内公交/地铁可达，具体线路请用地图实时查询",
        "indoor": indoor,
        "crowd_level": crowd,
        "best_time": best,
        "closed_weekday": closed,
        "suitable_for": suitable or ["成人", "朋友结伴"],
        "source_override": src,
    }


def F(
    name: str,
    kind: str,
    area: str,
    lat: float | None,
    lon: float | None,
    description: str,
    price_range: str,
    avg_cost: float,
    *,
    src: tuple[str, str] | None = None,
) -> dict[str, Any]:
    return {
        "name": name,
        "kind": kind,
        "area": area,
        "lat": lat,
        "lon": lon,
        "description": description,
        "price_range": price_range,
        "avg_cost": avg_cost,
        "source_override": src,
    }


def S(
    name: str,
    reason: str,
    price_level: int,
    avg_price: float,
    lat: float,
    lon: float,
    tags: list[str],
) -> dict[str, Any]:
    return {
        "name": name,
        "reason": reason,
        "price_level": price_level,
        "avg_price": avg_price,
        "lat": lat,
        "lon": lon,
        "tags": tags,
    }


def make_city(
    *,
    name: str,
    province: str,
    lat: float,
    lon: float,
    description: str,
    history_culture: str,
    best_season: str,
    transport_overview: str,
    tips: str,
    source_name: str,
    source_url: str,
    pois: list[dict[str, Any]],
    foods: list[dict[str, Any]],
    stay_areas: list[dict[str, Any]],
    verified_at: str = VERIFIED_AT,
) -> dict[str, Any]:
    for item in pois:
        override = item.pop("source_override", None)
        src_name, src_url = override if override else (source_name, source_url)
        item.update(
            {
                "source_name": src_name,
                "source_url": src_url,
                "source_tier": 1,
                "credibility": SEED_CREDIBILITY,
                "last_verified_at": verified_at,
            }
        )
    for item in foods:
        override = item.pop("source_override", None)
        src_name, src_url = override if override else (source_name, source_url)
        item.update(
            {
                "source_name": src_name,
                "source_url": src_url,
                "source_tier": 1 if override else 2,
                "credibility": SEED_CREDIBILITY,
                "last_verified_at": verified_at,
            }
        )
    return {
        "name": name,
        "province": province,
        "country": "中国",
        "lat": lat,
        "lon": lon,
        "description": description,
        "history_culture": history_culture,
        "best_season": best_season,
        "transport_overview": transport_overview,
        "tips": tips,
        "source_name": source_name,
        "source_url": source_url,
        "credibility": SEED_CREDIBILITY,
        "last_verified_at": verified_at,
        "pois": pois,
        "foods": foods,
        "stay_areas": stay_areas,
    }
