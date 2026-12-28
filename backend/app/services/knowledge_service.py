"""Personal travel knowledge base with lightweight local vector retrieval."""
from __future__ import annotations

import hashlib
import json
import math
import re
import uuid
from io import BytesIO
from pathlib import Path
from typing import Any

from PIL import Image

from ..db import now_iso
from . import local_ai

EMBED_DIM = 192
VALID_TYPES = {"city", "poi", "restaurant", "note", "photo", "preference", "trip"}
TYPE_LABELS = {
    "city": "去过的城市", "poi": "去过的景点", "restaurant": "喜欢的餐馆",
    "note": "旅行笔记", "photo": "旅行照片", "preference": "个人偏好", "trip": "历史攻略",
}
MAX_UPLOAD_BYTES = 8 * 1024 * 1024
ALLOWED_IMAGE_FORMATS = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp", "GIF": "gif"}


class KnowledgeError(RuntimeError):
    def __init__(self, message: str, *, code: str = "knowledge_error", status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


def embed_text(text: str) -> list[float]:
    """Hashed character n-gram embedding. Fully local, deterministic, no external service."""
    normalized = re.sub(r"\s+", " ", (text or "").lower()).strip()
    vec = [0.0] * EMBED_DIM
    if not normalized:
        return vec
    tokens: list[str] = []
    for seg in re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]+", normalized):
        if re.match(r"[a-z0-9]+", seg):
            tokens.append(seg)
            continue
        chars = list(seg)
        tokens.extend(chars)
        for n in (2, 3):
            for i in range(len(chars) - n + 1):
                tokens.append("".join(chars[i:i + n]))
    for token in tokens:
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(digest[:4], "little") % EMBED_DIM
        sign = 1.0 if digest[4] & 1 else -1.0
        weight = 1.4 if len(token) >= 2 else 0.7
        vec[idx] += sign * weight
    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0:
        vec = [round(v / norm, 6) for v in vec]
    return vec


def cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    return sum(x * y for x, y in zip(a, b))


def _item_to_public(row: Any) -> dict[str, Any]:
    d = dict(row)
    d.pop("embedding", None)
    try:
        d["tags"] = json.loads(d.get("tags") or "[]")
    except json.JSONDecodeError:
        d["tags"] = []
    try:
        d["metadata"] = json.loads(d.get("metadata") or "{}")
    except json.JSONDecodeError:
        d["metadata"] = {}
    return d


def get_item(ctx: Any, item_id: int, user_id: int) -> dict[str, Any] | None:
    conn = ctx.db.connect()
    try:
        row = conn.execute("SELECT * FROM knowledge_items WHERE id = ? AND user_id = ?", (item_id, user_id)).fetchone()
    finally:
        conn.close()
    return _item_to_public(row) if row else None


def _local_embedding_text(row: Any) -> str:
    try:
        tags = json.loads(row["tags"] or "[]")
    except (json.JSONDecodeError, TypeError):
        tags = []
    tag_text = " ".join(str(t) for t in tags if isinstance(t, str)) if isinstance(tags, list) else ""
    return f"{row['title']} {row['content']} {row['destination']} {tag_text}".strip()


def _text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


async def _local_vector_search(ctx: Any, user_id: int, query: str, rows: list[Any], limit: int) -> dict[str, Any] | None:
    """Semantic retrieval with the built-in local BGE embedding + reranker models.

    Returns None when the local gateway is offline or errors, so the caller can fall
    back to the always-available 192-d hash embedding search.
    """
    status = await local_ai.health(ctx)
    if not status.get("available") or local_ai.LOCAL_EMBED_MODEL not in (status.get("models") or []):
        return None
    candidates = list(rows)
    texts = [_local_embedding_text(r) for r in candidates]
    if not candidates:
        return {"items": [], "total": 0, "query": query, "retrieval": "local_bge_embeddings_rerank", "dimension": 512, "local_ai_used": True}
    conn = ctx.db.connect()
    try:
        cached_rows = conn.execute(
            "SELECT item_id, content_hash, embedding FROM knowledge_local_embeddings WHERE user_id = ? AND model = ?",
            (user_id, local_ai.LOCAL_EMBED_MODEL),
        ).fetchall()
    finally:
        conn.close()
    cached = {int(r["item_id"]): (r["content_hash"], r["embedding"]) for r in cached_rows}
    hashes = [_text_hash(t) for t in texts]
    missing_idx = [i for i, r in enumerate(candidates) if cached.get(int(r["id"]), (None, None))[0] != hashes[i]]
    vectors: dict[int, list[float]] = {}
    for i, r in enumerate(candidates):
        if i not in missing_idx:
            try:
                vec = json.loads(cached[int(r["id"])][1] or "[]")
                if isinstance(vec, list) and vec:
                    vectors[i] = [float(x) for x in vec]
            except (json.JSONDecodeError, TypeError, ValueError):
                missing_idx.append(i)
    try:
        if missing_idx:
            new_vectors: list[list[float]] = []
            for start in range(0, len(missing_idx), 16):
                chunk = missing_idx[start:start + 16]
                batch = await local_ai.embeddings(ctx, [texts[i] for i in chunk])
                new_vectors.extend(batch)
            now = now_iso()
            conn = ctx.db.connect()
            try:
                for i, vec in zip(missing_idx, new_vectors):
                    vectors[i] = vec
                    conn.execute(
                        """
                        INSERT INTO knowledge_local_embeddings (item_id, user_id, model, dim, content_hash, embedding, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(item_id) DO UPDATE SET user_id = excluded.user_id, model = excluded.model,
                            dim = excluded.dim, content_hash = excluded.content_hash, embedding = excluded.embedding,
                            updated_at = excluded.updated_at
                        """,
                        (int(candidates[i]["id"]), user_id, local_ai.LOCAL_EMBED_MODEL, len(vec), hashes[i], json.dumps(vec), now),
                    )
                conn.commit()
            finally:
                conn.close()
        q_cache = getattr(ctx, "_local_query_embedding_cache", None)
        if q_cache is None:
            q_cache = {}
            try:
                ctx._local_query_embedding_cache = q_cache
            except Exception:
                pass
        qvec = q_cache.get(query)
        if not qvec:
            qvec = (await local_ai.embeddings(ctx, [query]))[0]
            if len(q_cache) < 64:
                q_cache[query] = qvec
    except (local_ai.LocalAIError, ValueError, KeyError) as exc:
        import logging

        logging.getLogger(__name__).warning("Local BGE retrieval failed, using hash fallback: %s", exc)
        return None

    vector_scored: list[tuple[float, int]] = []
    for i in range(len(candidates)):
        vec = vectors.get(i)
        if vec and len(vec) == len(qvec):
            vector_scored.append((cosine(qvec, vec), i))
    vector_scored.sort(key=lambda x: x[0], reverse=True)
    shortlist = vector_scored[: max(limit, 12)]
    result_items: list[dict[str, Any]] = []
    reranked = False
    if shortlist and len(shortlist) > 1:
        try:
            rr = await local_ai.rerank(ctx, query, [texts[i] for _, i in shortlist], top_n=limit)
            if rr:
                reranked = True
                for entry in rr:
                    if 0 <= entry["index"] < len(shortlist):
                        cos_score, original_idx = shortlist[entry["index"]]
                        item = _item_to_public(candidates[original_idx])
                        item["score"] = round(float(entry["score"]), 4)
                        item["vector_score"] = round(cos_score, 4)
                        result_items.append(item)
                used = {id(x) for x in result_items}
                for cos_score, original_idx in shortlist:
                    if len(result_items) >= limit:
                        break
                    item = _item_to_public(candidates[original_idx])
                    if any(existing["id"] == item["id"] for existing in result_items):
                        continue
                    item["score"] = round(max(0.0, cos_score), 4)
                    item["vector_score"] = round(cos_score, 4)
                    result_items.append(item)
        except (local_ai.LocalAIError, ValueError, KeyError, TypeError) as exc:
            import logging

            logging.getLogger(__name__).warning("Local BGE rerank failed, using vector order: %s", exc)
    if not reranked:
        for cos_score, original_idx in shortlist[:limit]:
            item = _item_to_public(candidates[original_idx])
            item["score"] = round(max(0.0, cos_score), 4)
            item["vector_score"] = round(cos_score, 4)
            result_items.append(item)
    return {
        "items": result_items[:limit], "total": len(result_items[:limit]), "query": query,
        "retrieval": "local_bge_embeddings_rerank" if reranked else "local_bge_embeddings",
        "dimension": len(qvec), "local_ai_used": True, "reranked": reranked,
    }


async def list_items(ctx: Any, user_id: int, *, type_filter: str | None = None, q: str | None = None, destination: str | None = None, limit: int = 100, deep: bool = False) -> dict[str, Any]:
    conn = ctx.db.connect()
    try:
        rows = conn.execute("SELECT * FROM knowledge_items WHERE user_id = ? ORDER BY updated_at DESC, id DESC", (user_id,)).fetchall()
    finally:
        conn.close()
    items = [_item_to_public(r) for r in rows]
    if type_filter in VALID_TYPES:
        items = [i for i in items if i["type"] == type_filter]
    if destination:
        items = [i for i in items if i.get("destination") == destination]
    query = (q or "").strip()
    if query:
        candidates = []
        for r in rows:
            if type_filter in VALID_TYPES and r["type"] != type_filter:
                continue
            if destination and r["destination"] != destination:
                continue
            candidates.append(r)
        local_fallback = False
        if deep:
            local_result = await _local_vector_search(ctx, user_id, query, candidates, limit)
            if local_result is not None:
                return {**local_result, "type_labels": TYPE_LABELS}
            local_fallback = True
        qvec = embed_text(query)
        scored = []
        for r in candidates:
            try:
                vec = json.loads(r["embedding"] or "[]")
            except json.JSONDecodeError:
                vec = []
            if not vec:
                vec = embed_text(f"{r['title']} {r['content']} {r['destination']}")
            lexical = 1.0 if query.lower() in f"{r['title']} {r['content']} {r['destination']}".lower() else 0.0
            score = cosine(qvec, vec) + lexical * 0.25
            if score > 0.05 or lexical:
                item = _item_to_public(r)
                item["score"] = round(score, 4)
                scored.append(item)
        scored.sort(key=lambda x: x["score"], reverse=True)
        items = scored[:limit]
    else:
        items = items[:limit]
    return {
        "items": items, "total": len(items), "query": query,
        "retrieval": "local_hash_vector_cosine" if query else "recent",
        "type_labels": TYPE_LABELS, "dimension": EMBED_DIM, "local_ai_used": False,
        "deep_requested": bool(query and deep), "local_ai_fallback": bool(query and deep and local_fallback),
    }


def create_item(ctx: Any, user_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    title = str(payload.get("title") or "").strip()[:120]
    if not title:
        raise KnowledgeError("标题不能为空", code="validation_error", status=422)
    item_type = payload.get("type") if payload.get("type") in VALID_TYPES else "note"
    content = str(payload.get("content") or "").strip()[:5000]
    destination = str(payload.get("destination") or "").strip()[:40]
    raw_tags = payload.get("tags") or []
    if isinstance(raw_tags, str):
        raw_tags = [t.strip() for t in re.split(r"[,，、]", raw_tags) if t.strip()]
    tags = [str(t).strip()[:20] for t in raw_tags if str(t).strip()][:12] if isinstance(raw_tags, list) else []
    rating = payload.get("rating")
    try:
        rating = max(0.0, min(5.0, float(rating))) if rating not in (None, "") else None
    except (TypeError, ValueError):
        rating = None
    metadata = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
    image_path = payload.get("image_path")
    if image_path and not str(image_path).startswith("/uploads/knowledge/"):
        image_path = None
    embedding = embed_text(f"{title} {content} {destination} {' '.join(tags)}")
    now = now_iso()
    conn = ctx.db.connect()
    try:
        cur = conn.execute(
            """
            INSERT INTO knowledge_items (user_id, type, title, content, destination, tags, rating, metadata, image_path, embedding, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (user_id, item_type, title, content, destination, json.dumps(tags, ensure_ascii=False), rating, json.dumps(metadata, ensure_ascii=False), image_path, json.dumps(embedding), now, now),
        )
        item_id = int(cur.lastrowid)
        conn.commit()
    finally:
        conn.close()
    return get_item(ctx, item_id, user_id) or {}


def update_item(ctx: Any, item_id: int, user_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    existing = get_item(ctx, item_id, user_id)
    if not existing:
        raise KnowledgeError("知识条目不存在", code="not_found", status=404)
    title = str(payload.get("title", existing["title"])).strip()[:120] or existing["title"]
    item_type = payload.get("type", existing["type"]) if payload.get("type", existing["type"]) in VALID_TYPES else existing["type"]
    content = str(payload.get("content", existing["content"])).strip()[:5000]
    destination = str(payload.get("destination", existing["destination"])).strip()[:40]
    raw_tags = payload.get("tags", existing["tags"])
    if isinstance(raw_tags, str):
        raw_tags = [t.strip() for t in re.split(r"[,，、]", raw_tags) if t.strip()]
    tags = [str(t).strip()[:20] for t in raw_tags if str(t).strip()][:12] if isinstance(raw_tags, list) else existing["tags"]
    rating = payload.get("rating", existing.get("rating"))
    try:
        rating = max(0.0, min(5.0, float(rating))) if rating not in (None, "") else None
    except (TypeError, ValueError):
        rating = existing.get("rating")
    image_path = existing.get("image_path")
    if "image_path" in payload:
        candidate = payload.get("image_path")
        image_path = candidate if candidate and str(candidate).startswith("/uploads/knowledge/") else None
    embedding = embed_text(f"{title} {content} {destination} {' '.join(tags)}")
    conn = ctx.db.connect()
    try:
        conn.execute(
            """
            UPDATE knowledge_items SET type = ?, title = ?, content = ?, destination = ?, tags = ?, rating = ?,
                                       image_path = ?, embedding = ?, updated_at = ?
            WHERE id = ? AND user_id = ?
            """,
            (item_type, title, content, destination, json.dumps(tags, ensure_ascii=False), rating, image_path, json.dumps(embedding), now_iso(), item_id, user_id),
        )
        conn.commit()
    finally:
        conn.close()
    return get_item(ctx, item_id, user_id) or {}


def delete_item(ctx: Any, item_id: int, user_id: int) -> None:
    existing = get_item(ctx, item_id, user_id)
    if not existing:
        raise KnowledgeError("知识条目不存在", code="not_found", status=404)
    conn = ctx.db.connect()
    try:
        conn.execute("DELETE FROM knowledge_items WHERE id = ? AND user_id = ?", (item_id, user_id))
        conn.commit()
    finally:
        conn.close()


def _save_upload_bytes(ctx: Any, data: bytes, folder: str, prefix: str = "") -> str:
    if len(data) == 0:
        raise KnowledgeError("图片文件为空", code="validation_error", status=422)
    if len(data) > MAX_UPLOAD_BYTES:
        raise KnowledgeError("图片大小不能超过 8MB", code="file_too_large", status=413)
    try:
        with Image.open(BytesIO(data)) as img:
            fmt = (img.format or "").upper()
            img.verify()
    except Exception as exc:
        raise KnowledgeError("上传的文件不是有效图片", code="invalid_image", status=422) from exc
    if fmt not in ALLOWED_IMAGE_FORMATS:
        raise KnowledgeError("仅支持 JPG / PNG / WEBP / GIF 图片", code="invalid_image", status=422)
    ext = ALLOWED_IMAGE_FORMATS[fmt]
    out_dir = ctx.uploads_dir / folder
    out_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{prefix}{uuid.uuid4().hex}.{ext}"
    (out_dir / filename).write_bytes(data)
    return f"/uploads/{folder}/{filename}"


def save_knowledge_photo(ctx: Any, data: bytes) -> str:
    return _save_upload_bytes(ctx, data, "knowledge/kb")


def get_preferences(ctx: Any, user_id: int) -> dict[str, Any]:
    conn = ctx.db.connect()
    try:
        row = conn.execute("SELECT * FROM user_preferences WHERE user_id = ?", (user_id,)).fetchone()
    finally:
        conn.close()
    if not row:
        return {"likes": [], "dislikes": [], "pace": "moderate", "dietary": "", "notes": "", "updated_at": None}
    d = dict(row)
    try:
        d["likes"] = json.loads(d.get("likes") or "[]")
        d["dislikes"] = json.loads(d.get("dislikes") or "[]")
    except json.JSONDecodeError:
        d["likes"], d["dislikes"] = [], []
    d.pop("user_id", None)
    return d


def save_preferences(ctx: Any, user_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    current = get_preferences(ctx, user_id)
    likes = payload.get("likes", current["likes"])
    dislikes = payload.get("dislikes", current["dislikes"])
    if isinstance(likes, str):
        likes = [t.strip() for t in re.split(r"[,，、]", likes) if t.strip()]
    if isinstance(dislikes, str):
        dislikes = [t.strip() for t in re.split(r"[,，、]", dislikes) if t.strip()]
    likes = [str(x).strip()[:20] for x in likes if str(x).strip()][:15] if isinstance(likes, list) else []
    dislikes = [str(x).strip()[:20] for x in dislikes if str(x).strip()][:15] if isinstance(dislikes, list) else []
    pace = payload.get("pace", current["pace"]) if payload.get("pace", current["pace"]) in ("relaxed", "moderate", "intense") else current["pace"]
    dietary = str(payload.get("dietary", current["dietary"]) or "").strip()[:200]
    notes = str(payload.get("notes", current["notes"]) or "").strip()[:500]
    conn = ctx.db.connect()
    try:
        conn.execute(
            """
            INSERT INTO user_preferences (user_id, likes, dislikes, pace, dietary, notes, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET likes = excluded.likes, dislikes = excluded.dislikes, pace = excluded.pace,
                dietary = excluded.dietary, notes = excluded.notes, updated_at = excluded.updated_at
            """,
            (user_id, json.dumps(likes, ensure_ascii=False), json.dumps(dislikes, ensure_ascii=False), pace, dietary, notes, now_iso()),
        )
        conn.commit()
    finally:
        conn.close()
    return get_preferences(ctx, user_id)


def import_trip(ctx: Any, user_id: int, trip_id: int) -> dict[str, Any]:
    conn = ctx.db.connect()
    try:
        row = conn.execute("SELECT * FROM trips WHERE id = ?", (trip_id,)).fetchone()
        if not row:
            raise KnowledgeError("行程不存在", code="not_found", status=404)
        if row["owner_id"] != user_id:
            member = conn.execute("SELECT 1 FROM trip_members WHERE trip_id = ? AND user_id = ?", (trip_id, user_id)).fetchone()
            if not member:
                raise KnowledgeError("行程不存在或无权访问", code="not_found", status=404)
        existing = conn.execute(
            "SELECT id FROM knowledge_items WHERE user_id = ? AND type = 'trip' AND json_extract(metadata, '$.trip_id') = ?",
            (user_id, trip_id),
        ).fetchone()
        if existing:
            raise KnowledgeError("该行程已导入到知识库", code="already_imported", status=409)
        plan = None
        if row["selected_plan_id"]:
            plan = conn.execute("SELECT * FROM plans WHERE id = ? AND trip_id = ?", (row["selected_plan_id"], trip_id)).fetchone()
        if plan is None:
            plan = conn.execute("SELECT * FROM plans WHERE trip_id = ? ORDER BY total_score DESC LIMIT 1", (trip_id,)).fetchone()
        if plan is None:
            raise KnowledgeError("该行程暂无方案可导入", code="no_plan", status=422)
        itinerary = json.loads(plan["itinerary"] or "{}")
        attraction_names = [i["title"] for d in itinerary.get("days", []) for i in d.get("items", []) if i.get("type") == "attraction"]
        content_lines = [f"行程：{row['start_date']} 起 {row['days']} 天，目的地 {row['destination_name']}"]
        for d in itinerary.get("days", []):
            names = [i["title"] for i in d.get("items", []) if i.get("type") == "attraction"]
            content_lines.append(f"第{d.get('day')}天：{'、'.join(names) if names else '自由活动'}")
        content_lines.append(f"方案：{plan['name']}；{plan['summary']}")
    finally:
        conn.close()
    return create_item(ctx, user_id, {
        "type": "trip", "title": f"{row['destination_name']} {row['days']}天行程记录",
        "content": "\n".join(content_lines), "destination": row["destination_name"],
        "tags": ["历史攻略", row["destination_name"]] + attraction_names[:5],
        "metadata": {"trip_id": trip_id, "plan_id": plan["id"], "attractions": attraction_names[:20]},
    })


def stats(ctx: Any, user_id: int) -> dict[str, Any]:
    conn = ctx.db.connect()
    try:
        rows = conn.execute("SELECT type, COUNT(*) AS c FROM knowledge_items WHERE user_id = ? GROUP BY type", (user_id,)).fetchall()
        cities = conn.execute("SELECT DISTINCT destination FROM knowledge_items WHERE user_id = ? AND destination != ''", (user_id,)).fetchall()
        total = conn.execute("SELECT COUNT(*) AS c FROM knowledge_items WHERE user_id = ?", (user_id,)).fetchone()
        fav = conn.execute("SELECT title, destination FROM knowledge_items WHERE user_id = ? AND type = 'restaurant' ORDER BY rating DESC NULLS LAST, id DESC LIMIT 3", (user_id,)).fetchall()
    finally:
        conn.close()
    return {
        "total": int(total["c"]) if total else 0,
        "by_type": {r["type"]: int(r["c"]) for r in rows},
        "cities": [r["destination"] for r in cities if r["destination"]],
        "favorite_restaurants": [dict(r) for r in fav],
    }
