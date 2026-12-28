"""Built-in hiking routes (OpenStreetMap trail data) with offline geometry, waypoints and recommendations."""
from __future__ import annotations

import json
import logging
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from ..db import now_iso

logger = logging.getLogger(__name__)

SEED_FILE = Path(__file__).resolve().parent.parent / "seed" / "hiking_routes.json"
DIFFICULTY_LABELS = {"easy": "入门", "moderate": "进阶", "hard": "挑战", "expert": "专业"}
DIFFICULTY_ORDER = {"easy": 1, "moderate": 2, "hard": 3, "expert": 4}
REGION_ORDER = ["华东", "华北", "华中", "华南", "西南", "西北", "东北"]

# Short names commonly used by hikers; used for assistant matching only.
ROUTE_ALIASES: dict[str, list[str]] = {
    "kailash-kora": ["冈仁波齐", "冈仁波齐转山", "转山"],
    "tiger-leaping-gorge": ["虎跳峡", "虎跳峡高路", "虎跳峡高路徒步"],
    "wugongshan-trail": ["武功山"],
    "huihang-ancient-road": ["徽杭古道"],
    "mount-hua-trail": ["华山"],
    "huangshan-trail": ["黄山"],
    "mount-sanqing-trail": ["三清山"],
    "li-river-trail": ["漓江", "漓江徒步"],
    "emei-golden-peak": ["峨眉山", "峨眉山登顶"],
    "changchuanbi": ["长穿毕", "长坪沟穿越毕棚沟"],
    "qizanggou": ["七藏沟"],
    "south-taihang": ["南太行", "南太行穿越"],
    "meili-kora": ["梅里外转", "梅里雪山外转"],
    "wusun-ancient-road": ["乌孙古道", "新疆乌孙古道"],
    "zhagana-traverse": ["扎尕那", "扎尕那穿越"],
    "three-gorges-summit": ["三峡之巅"],
    "qingliangfeng-north-loop": ["清凉峰", "清凉峰北环线"],
    "tianmu-seven-peaks": ["天目七尖", "七尖穿越"],
    "ninghai-trail": ["宁海登山步道", "宁海步道"],
    "xishan-three-peaks": ["西山三峰", "西山三峰路线"],
    "qiniangshan-trail": ["七娘山", "七娘山主峰科考线"],
    "jinniu-ancient-road": ["金牛道", "古蜀道", "古蜀道金牛道"],
    "hangzhou-west-lake-biaoyi": ["西湖标毅线", "杭州西湖标毅线", "标毅线"],
    "wutaishan-loop": ["五台山", "五台山环线", "朝台"],
    "yubeng-binghu": ["雨崩冰湖", "雨崩冰湖线"],
    "yubeng-shenpu": ["雨崩神瀑", "雨崩神瀑线"],
    "three-gorges-ridge": ["三峡龙脊"],
    "jiufengshan-trail": ["九峰山", "九峰山徒步路线"],
}

DATA_NOTE = (
    "路线轨迹来自 OpenStreetMap（© OpenStreetMap contributors，ODbL 1.0）；里程按轨迹几何估算，"
    "累计爬升与参考耗时按公开高程（OpenTopoData SRTM90m）与 Naismith 法则近似估算，"
    "可能与实际路线/官方数据有偏差；评分与热门度为内置编辑推荐分，非平台实时评分。"
    "出行前请查询当地天气、景区公告与开放/封山信息，切勿进入未开放区域。"
)


class HikingError(RuntimeError):
    def __init__(self, message: str, *, code: str = "hiking_not_found", status: int = 404):
        super().__init__(message)
        self.code = code
        self.status = status


@lru_cache(maxsize=1)
def _load_seed() -> list[dict[str, Any]]:
    try:
        return json.loads(SEED_FILE.read_text(encoding="utf-8"))
    except Exception as exc:  # pragma: no cover - seed file missing/corrupt
        logger.warning("Hiking seed data unavailable: %s", exc)
        return []


def _jload(value: Any, default: Any) -> Any:
    if isinstance(value, (list, dict)):
        return value
    if not value:
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def seed_hiking_routes(db: Any) -> int:
    """Insert missing built-in hiking routes (idempotent by slug)."""
    routes = _load_seed()
    if not routes:
        return 0
    now = now_iso()
    inserted = 0
    with db.tx() as conn:
        for r in routes:
            existing = conn.execute("SELECT id FROM hiking_routes WHERE slug = ?", (r["slug"],)).fetchone()
            if existing:
                continue
            conn.execute(
                """
                INSERT INTO hiking_routes
                (slug, name, name_en, region, province, city, nearby_destination, distance_km, elevation_gain_m,
                 duration_hours, suggested_days, duration_note, difficulty, rating, popularity, rating_source,
                 best_season, highlights, description, tips, warnings, access, tags, is_loop, waypoints,
                 segments, elevation_profile, osm_id, source_name, source_url, source_license, is_seed,
                 created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (
                    r["slug"], r["name"], r.get("name_en", ""), r.get("region", ""), r.get("province", ""),
                    r.get("city", ""), r.get("nearby_destination", ""), float(r.get("distance_km") or 0),
                    r.get("elevation_gain_m"), float(r.get("duration_hours") or 0),
                    int(r.get("suggested_days") or 1), r.get("duration_note", ""), r.get("difficulty", "moderate"),
                    float(r.get("rating") or 0), int(r.get("popularity") or 0), r.get("rating_source", ""),
                    r.get("best_season", ""), r.get("highlights", ""), r.get("description", ""), r.get("tips", ""),
                    r.get("warnings", ""), r.get("access", ""), json.dumps(r.get("tags") or [], ensure_ascii=False),
                    int(bool(r.get("loop"))), json.dumps(r.get("waypoints") or [], ensure_ascii=False),
                    json.dumps(r.get("segments") or [], ensure_ascii=False),
                    json.dumps(r.get("elevation_profile") or [], ensure_ascii=False),
                    r.get("osm_id"), r.get("source_name", ""), r.get("source_url", ""), r.get("source_license", ""),
                    now, now,
                ),
            )
            inserted += 1
    if inserted:
        logger.info("Seeded %d hiking routes", inserted)
    return inserted


def _summary(row: Any) -> dict[str, Any]:
    tags = _jload(row["tags"], [])
    waypoints = _jload(row["waypoints"], [])
    start = waypoints[0] if waypoints else {}
    difficulty = row["difficulty"] or "moderate"
    return {
        "id": int(row["id"]), "slug": row["slug"], "name": row["name"], "name_en": row["name_en"] or "",
        "region": row["region"] or "", "province": row["province"] or "", "city": row["city"] or "",
        "nearby_destination": row["nearby_destination"] or "",
        "distance_km": float(row["distance_km"] or 0), "elevation_gain_m": row["elevation_gain_m"],
        "duration_hours": float(row["duration_hours"] or 0), "suggested_days": int(row["suggested_days"] or 1),
        "duration_note": row["duration_note"] or "",
        "difficulty": difficulty, "difficulty_label": DIFFICULTY_LABELS.get(difficulty, difficulty),
        "rating": float(row["rating"] or 0), "popularity": int(row["popularity"] or 0),
        "rating_source": row["rating_source"] or "", "best_season": row["best_season"] or "",
        "highlights": row["highlights"] or "", "tags": tags if isinstance(tags, list) else [],
        "is_loop": bool(row["is_loop"]),
        "start_lat": start.get("lat"), "start_lon": start.get("lon"),
        "source_name": row["source_name"] or "", "source_url": row["source_url"] or "",
    }


def _detail(row: Any) -> dict[str, Any]:
    data = _summary(row)
    data.update({
        "description": row["description"] or "", "tips": row["tips"] or "", "warnings": row["warnings"] or "",
        "access": row["access"] or "",
        "waypoints": _jload(row["waypoints"], []),
        "segments": _jload(row["segments"], []),
        "elevation_profile": _jload(row["elevation_profile"], []),
        "osm_id": row["osm_id"], "source_license": row["source_license"] or "",
        "data_note": DATA_NOTE,
    })
    return data


def _all_rows(ctx: Any) -> list[Any]:
    conn = ctx.db.connect()
    try:
        return conn.execute("SELECT * FROM hiking_routes ORDER BY rating DESC, popularity DESC, id ASC").fetchall()
    finally:
        conn.close()


def _fetch_rows(ctx: Any) -> list[Any]:
    rows = _all_rows(ctx)
    if rows:
        return rows
    # Graceful lazy seed in case the app was started with seeding disabled.
    try:
        seed_hiking_routes(ctx.db)
    except Exception as exc:  # pragma: no cover
        logger.warning("Lazy hiking seed failed: %s", exc)
    return _all_rows(ctx)


def list_routes(
    ctx: Any, *, q: str = "", region: str = "", province: str = "", difficulty: str = "", sort: str = "rating", limit: int = 60
) -> dict[str, Any]:
    q = (q or "").strip()[:60]
    region = (region or "").strip()[:20]
    province = (province or "").strip()[:20]
    difficulty = (difficulty or "").strip()[:20]
    like = f"%{q}%"
    conn = ctx.db.connect()
    try:
        rows = conn.execute(
            """
            SELECT * FROM hiking_routes
            WHERE (? = '' OR name LIKE ? OR name_en LIKE ? OR city LIKE ? OR province LIKE ? OR highlights LIKE ?
                   OR description LIKE ? OR tags LIKE ?)
              AND (? = '' OR region = ?)
              AND (? = '' OR province = ?)
              AND (? = '' OR difficulty = ?)
            """,
            (q, like, like, like, like, like, like, like, region, region, province, province, difficulty, difficulty),
        ).fetchall()
        all_rows = conn.execute("SELECT region, province, difficulty FROM hiking_routes").fetchall()
    finally:
        conn.close()
    summaries = [_summary(r) for r in rows]
    if sort == "popularity":
        summaries.sort(key=lambda r: (-r["popularity"], -r["rating"], r["id"]))
    elif sort == "distance":
        summaries.sort(key=lambda r: (r["distance_km"], -r["rating"]))
    elif sort == "duration":
        summaries.sort(key=lambda r: (r["duration_hours"], -r["rating"]))
    elif sort == "days":
        summaries.sort(key=lambda r: (r["suggested_days"], -r["rating"], -r["popularity"]))
    else:
        summaries.sort(key=lambda r: (-r["rating"], -r["popularity"], r["id"]))
    limit = max(1, min(int(limit or 60), 100))
    regions = sorted({r["region"] for r in all_rows if r["region"]}, key=lambda x: REGION_ORDER.index(x) if x in REGION_ORDER else 99)
    provinces = sorted({r["province"] for r in all_rows if r["province"]})
    difficulties = sorted({r["difficulty"] for r in all_rows if r["difficulty"]}, key=lambda x: DIFFICULTY_ORDER.get(x, 99))
    return {
        "routes": summaries[:limit], "total": len(summaries), "all_total": len(all_rows),
        "facets": {
            "regions": [{"key": x, "label": x} for x in regions],
            "provinces": [{"key": x, "label": x} for x in provinces],
            "difficulties": [{"key": x, "label": DIFFICULTY_LABELS.get(x, x)} for x in difficulties],
            "suggested_days": [{"key": 1, "label": "单日"}, {"key": 2, "label": "2 天及以上"}],
        },
        "data_note": DATA_NOTE,
    }


def get_route(ctx: Any, route_id: int) -> dict[str, Any]:
    conn = ctx.db.connect()
    try:
        row = conn.execute("SELECT * FROM hiking_routes WHERE id = ?", (int(route_id),)).fetchone()
    finally:
        conn.close()
    if not row:
        raise HikingError("徒步路线不存在", code="not_found", status=404)
    return _detail(row)


def _is_near(route: dict[str, Any], destination: str) -> bool:
    dest = (destination or "").strip()
    if not dest:
        return False
    nearby = route.get("nearby_destination") or ""
    city = route.get("city") or ""
    province = route.get("province") or ""
    if nearby and (dest == nearby or dest in nearby or nearby in dest):
        return True
    if city and (dest in city or city.startswith(dest)):
        return True
    # Province-level trips (e.g. destination "云南") match routes in that province.
    if province and len(dest) >= 2 and (dest in province or province.startswith(dest)):
        return True
    return False


def recommend_routes(
    ctx: Any, *, destination: str = "", limit: int = 3, single_day_only: bool = False, exclude_slugs: set[str] | None = None
) -> list[dict[str, Any]]:
    """Rank built-in routes by proximity to the trip destination + editorial rating/popularity."""
    limit = max(1, min(int(limit or 3), 6))
    rows = _fetch_rows(ctx)
    items = [_summary(r) for r in rows]
    if single_day_only:
        items = [r for r in items if r["suggested_days"] <= 1]
    exclude = exclude_slugs or set()
    items = [r for r in items if r["slug"] not in exclude]
    scored = []
    for r in items:
        near = _is_near(r, destination)
        score = r["rating"] * 20 + r["popularity"] * 0.5 + (45 if near else 0)
        r["nearby"] = near
        if near:
            hot = "高分热门" if (r["rating"] >= 4.7 or r["popularity"] >= 88) else "口碑推荐"
            r["reason"] = f"靠近本次目的地「{destination}」 · {hot}"
        else:
            r["reason"] = "全国高分热门路线" if r["rating"] >= 4.7 else "全国口碑推荐路线"
        scored.append((score, r))
    scored.sort(key=lambda x: (-x[0], -x[1]["rating"], -x[1]["popularity"], x[1]["id"]))
    results = [r for _, r in scored[:limit]]
    # Prefer at least one route in a different region so recommendations are not all local.
    return results


def _norm(text: str) -> str:
    return re.sub(r"[\s·：:（）()\-—_/，,。.、]+", "", str(text or "")).lower()


def _matches(route: dict[str, Any], norm_text: str) -> bool:
    if not norm_text:
        return False
    candidates = [route.get("name"), route.get("name_en"), route.get("slug")]
    candidates.extend(ROUTE_ALIASES.get(route.get("slug", ""), []))
    for cand in candidates:
        n = _norm(cand or "")
        if len(n) >= 2 and n in norm_text:
            return True
    return False


def match_routes_in_text(ctx: Any, message: str, *, single_day_only: bool = False) -> list[dict[str, Any]]:
    norm_text = _norm(message)
    rows = _fetch_rows(ctx)
    matched = []
    for r in rows:
        s = _summary(r)
        if single_day_only and s["suggested_days"] > 1:
            continue
        if _matches(s, norm_text):
            matched.append(s)
    # Longer names first, then rating/popularity.
    matched.sort(key=lambda r: (-len(_norm(r["name"])), -r["rating"], -r["popularity"]))
    return matched


def find_route_by_name(ctx: Any, name: str, *, single_day_only: bool = False) -> dict[str, Any] | None:
    norm_q = _norm(name)
    if not norm_q:
        return None
    rows = _fetch_rows(ctx)
    best: tuple[int, Any] | None = None
    for r in rows:
        s = _summary(r)
        if single_day_only and s["suggested_days"] > 1:
            continue
        names = [s["name"], s["name_en"], s["slug"], *ROUTE_ALIASES.get(s["slug"], [])]
        for cand in names:
            n = _norm(cand)
            if not n:
                continue
            if norm_q == n:
                best = (1000, r)
                break
            if norm_q in n or n in norm_q:
                score = len(n) if n in norm_q else len(norm_q)
                if best is None or score > best[0]:
                    best = (score, r)
        if best and best[0] == 1000:
            break
    return _detail(best[1]) if best else None
