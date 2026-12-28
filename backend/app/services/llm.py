"""OpenAI-compatible model gateway with encrypted keys, routing and fallback."""
from __future__ import annotations

import base64
import json
import logging
import re
import time
import uuid
from pathlib import Path
from typing import Any

import httpx
from PIL import Image
from io import BytesIO

from ..db import now_iso
from ..net import URLNotAllowed, safe_request, validate_public_url
from ..security import decrypt_secret, encrypt_secret, mask_secret
from . import local_ai

logger = logging.getLogger(__name__)

CHAT_FUNCTIONS = ["requirement_parsing", "deep_reasoning", "guide_generation", "summarization", "assistant"]
ALL_FUNCTIONS = CHAT_FUNCTIONS + ["image_generation", "video_generation", "embedding"]
CHAT_MODEL_TYPES = {"chat", "reasoning", "multimodal"}
MODEL_TYPES = {"chat", "reasoning", "multimodal", "image", "video", "embedding"}

IMAGE_SIZES = {
    "1:1": "1024x1024",
    "16:9": "1536x1024",
    "9:16": "1024x1536",
    "4:3": "1536x1024",
    "3:4": "1024x1536",
}


class ModelError(RuntimeError):
    def __init__(self, message: str, *, code: str = "model_error", status: int = 502):
        super().__init__(message)
        self.code = code
        self.status = status


class ModelNotConfigured(ModelError):
    def __init__(self, message: str = "尚未配置可用的大模型，请前往“模型管理”添加并启用模型。"):
        super().__init__(message, code="model_not_configured", status=400)


def _sanitize(text: str, api_key: str = "") -> str:
    if api_key:
        text = text.replace(api_key, "***")
    text = re.sub(r"(sk-[A-Za-z0-9_\-]{6})[A-Za-z0-9_\-]+", r"\1***", text)
    return text[:500]


def _safe_json_loads(text: str | None, default: Any) -> Any:
    if not text:
        return default
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return default


def row_to_public(row: Any) -> dict[str, Any]:
    d = dict(row)
    api_key = ""  # stored value is encrypted; caller may pass decrypted key via extra field
    d.pop("api_key_enc", None)
    d["functions"] = _safe_json_loads(d.get("functions"), [])
    d["params"] = _safe_json_loads(d.get("params"), {})
    d["enabled"] = bool(d.get("enabled"))
    d["is_default"] = bool(d.get("is_default"))
    d["has_api_key"] = bool(d.pop("_has_key", False))
    d["api_key_masked"] = d.pop("_masked", "")
    return d


def _public_row(ctx: Any, row: Any) -> dict[str, Any]:
    d = dict(row)
    key = decrypt_secret(ctx, d.get("api_key_enc", ""))
    d["_has_key"] = bool(key)
    d["_masked"] = mask_secret(key) if key else ""
    d.pop("api_key_enc", None)
    return row_to_public(d)


def _validate_base_url(base_url: str) -> str:
    url = base_url.strip().rstrip("/")
    validate_public_url(url)
    return url


def list_models(ctx: Any) -> list[dict[str, Any]]:
    conn = ctx.db.connect()
    try:
        # User-configured models are listed before built-in local models; priority orders within each group.
        rows = conn.execute(
            "SELECT * FROM models ORDER BY CASE WHEN provider = ? THEN 1 ELSE 0 END, priority ASC, id ASC",
            (local_ai.LOCAL_PROVIDER,),
        ).fetchall()
    finally:
        conn.close()
    return [_public_row(ctx, r) for r in rows]


def get_model(ctx: Any, model_pk: int, *, decrypt: bool = False) -> dict[str, Any] | None:
    conn = ctx.db.connect()
    try:
        row = conn.execute("SELECT * FROM models WHERE id = ?", (model_pk,)).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    pub = _public_row(ctx, row)
    if decrypt:
        pub["api_key"] = decrypt_secret(ctx, row["api_key_enc"])
    return pub


def create_model(ctx: Any, payload: dict[str, Any]) -> dict[str, Any]:
    name = str(payload.get("name", "")).strip()
    model_id = str(payload.get("model_id", "")).strip()
    base_url = str(payload.get("base_url", "")).strip()
    model_type = str(payload.get("model_type", "chat")).strip()
    if str(payload.get("provider", "")).strip() == local_ai.LOCAL_PROVIDER:
        raise ModelError("内置本地模型由系统自动检测和管理，不能手动新增为 local-ai 供应商。", code="validation_error", status=422)
    if not name or not model_id or not base_url:
        raise ModelError("供应商名称、接口地址和模型 ID 不能为空", code="validation_error", status=422)
    if model_type not in MODEL_TYPES:
        raise ModelError("不支持的模型类型", code="validation_error", status=422)
    try:
        base_url = _validate_base_url(base_url)
    except URLNotAllowed as exc:
        raise ModelError(f"接口地址不可用：{exc}", code="invalid_url", status=422) from exc
    functions = [f for f in payload.get("functions", []) if f in ALL_FUNCTIONS]
    params = payload.get("params") or {}
    if not isinstance(params, dict):
        params = {}
    now = now_iso()
    conn = ctx.db.connect()
    try:
        cur = conn.execute(
            """
            INSERT INTO models (name, provider, base_url, api_key_enc, model_id, model_type, functions,
                                params, enabled, is_default, priority, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
            """,
            (
                name, str(payload.get("provider", "custom")).strip() or "custom", base_url,
                encrypt_secret(ctx, str(payload.get("api_key", "")).strip()), model_id, model_type,
                json.dumps(functions, ensure_ascii=False), json.dumps(params, ensure_ascii=False),
                int(bool(payload.get("enabled", True))), int(payload.get("priority", 100) or 100),
                now, now,
            ),
        )
        pk = int(cur.lastrowid)
        conn.commit()
    finally:
        conn.close()
    return get_model(ctx, pk) or {}


def update_model(ctx: Any, model_pk: int, payload: dict[str, Any]) -> dict[str, Any]:
    conn = ctx.db.connect()
    try:
        row = conn.execute("SELECT * FROM models WHERE id = ?", (model_pk,)).fetchone()
        if not row:
            raise ModelError("模型配置不存在", code="not_found", status=404)
        existing = _public_row(ctx, row)
        enc_key = row["api_key_enc"] or ""
        is_local = row["provider"] == local_ai.LOCAL_PROVIDER

        name = str(payload.get("name", existing["name"])).strip()
        if not name:
            raise ModelError("供应商名称不能为空", code="validation_error", status=422)
        raw_functions = payload.get("functions", existing["functions"])
        functions = [f for f in raw_functions if f in ALL_FUNCTIONS] if isinstance(raw_functions, list) else existing["functions"]
        raw_params = payload.get("params", existing["params"])
        params = raw_params if isinstance(raw_params, dict) else existing["params"]
        enabled = int(bool(payload.get("enabled", existing["enabled"])))
        priority = int(payload.get("priority", existing["priority"]) or 100)
        if is_local:
            # Built-in local models keep their fixed gateway identity, type and functions.
            provider = local_ai.LOCAL_PROVIDER
            base_url = row["base_url"]
            model_id = row["model_id"]
            model_type = row["model_type"]
            functions = existing["functions"]
            enc_key = ""
        else:
            provider = str(payload.get("provider", existing["provider"])).strip() or "custom"
            base_url_input = str(payload.get("base_url", existing["base_url"])).strip()
            try:
                base_url = _validate_base_url(base_url_input)
            except URLNotAllowed as exc:
                raise ModelError(f"接口地址不可用：{exc}", code="invalid_url", status=422) from exc
            model_id = str(payload.get("model_id", existing["model_id"])).strip()
            if not model_id:
                raise ModelError("模型 ID 不能为空", code="validation_error", status=422)
            model_type = str(payload.get("model_type", existing["model_type"])).strip()
            if model_type not in MODEL_TYPES:
                raise ModelError("不支持的模型类型", code="validation_error", status=422)
            if payload.get("api_key"):
                enc_key = encrypt_secret(ctx, str(payload["api_key"]).strip())
            elif payload.get("clear_api_key"):
                enc_key = ""

        conn.execute(
            """
            UPDATE models
            SET name = ?, provider = ?, base_url = ?, api_key_enc = ?, model_id = ?, model_type = ?,
                functions = ?, params = ?, enabled = ?, priority = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                name, provider, base_url, enc_key, model_id, model_type,
                json.dumps(functions, ensure_ascii=False), json.dumps(params, ensure_ascii=False),
                enabled, priority, now_iso(), model_pk,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return get_model(ctx, model_pk) or {}


def delete_model(ctx: Any, model_pk: int) -> None:
    conn = ctx.db.connect()
    try:
        row = conn.execute("SELECT provider FROM models WHERE id = ?", (model_pk,)).fetchone()
        if not row:
            raise ModelError("模型配置不存在", code="not_found", status=404)
        if row["provider"] == local_ai.LOCAL_PROVIDER:
            raise ModelError("内置本地模型由系统自动管理，不能删除；可停用或调整优先级/路由。", code="validation_error", status=422)
        conn.execute("DELETE FROM models WHERE id = ?", (model_pk,))
        conn.execute("UPDATE function_routes SET model_id = NULL WHERE model_id = ?", (model_pk,))
        conn.commit()
    finally:
        conn.close()


def set_default_model(ctx: Any, model_pk: int) -> dict[str, Any]:
    model = get_model(ctx, model_pk)
    if not model:
        raise ModelError("模型配置不存在", code="not_found", status=404)
    if model["model_type"] not in CHAT_MODEL_TYPES:
        raise ModelError("只有对话类模型可以设为默认聊天模型", code="validation_error", status=422)
    conn = ctx.db.connect()
    try:
        if model["provider"] == local_ai.LOCAL_PROVIDER:
            configured = conn.execute(
                "SELECT id FROM models WHERE enabled = 1 AND provider != ? AND model_type IN ('chat', 'reasoning', 'multimodal') LIMIT 1",
                (local_ai.LOCAL_PROVIDER,),
            ).fetchone()
            if configured:
                raise ModelError(
                    "已配置的对话模型优先于内置本地模型，默认聊天模型不能设为本地模型；如需使用本地模型，请在“功能路由分配”中显式指定，或先停用已配置的对话模型。",
                    code="configured_model_preferred", status=409,
                )
        conn.execute("UPDATE models SET is_default = 0")
        conn.execute("UPDATE models SET is_default = 1, enabled = 1, updated_at = ? WHERE id = ?", (now_iso(), model_pk))
        conn.commit()
    finally:
        conn.close()
    return get_model(ctx, model_pk) or {}


def get_routes(ctx: Any) -> dict[str, int | None]:
    conn = ctx.db.connect()
    try:
        rows = conn.execute("SELECT function_name, model_id FROM function_routes").fetchall()
    finally:
        conn.close()
    return {r["function_name"]: r["model_id"] for r in rows}


def set_routes(ctx: Any, routes: dict[str, Any]) -> dict[str, int | None]:
    conn = ctx.db.connect()
    try:
        for function_name, model_id in routes.items():
            if function_name not in ALL_FUNCTIONS:
                continue
            if model_id in (None, "", 0, "0"):
                conn.execute("DELETE FROM function_routes WHERE function_name = ?", (function_name,))
            else:
                conn.execute(
                    "INSERT INTO function_routes (function_name, model_id, updated_at) VALUES (?, ?, ?) "
                    "ON CONFLICT(function_name) DO UPDATE SET model_id = excluded.model_id, updated_at = excluded.updated_at",
                    (function_name, int(model_id), now_iso()),
                )
        conn.commit()
    finally:
        conn.close()
    return get_routes(ctx)


def _decrypt_model(ctx: Any, model_pk: int) -> dict[str, Any]:
    model = get_model(ctx, model_pk, decrypt=True)
    if not model:
        raise ModelError("模型配置不存在", code="not_found", status=404)
    return model


def resolve_models(ctx: Any, function_name: str) -> list[dict[str, Any]]:
    want_image = function_name == "image_generation"
    allowed_types = {"image"} if want_image else CHAT_MODEL_TYPES
    routes = get_routes(ctx)
    conn = ctx.db.connect()
    try:
        rows = conn.execute("SELECT id FROM models WHERE enabled = 1 ORDER BY priority ASC, id ASC").fetchall()
    finally:
        conn.close()
    models: list[dict[str, Any]] = []
    for r in rows:
        m = _decrypt_model(ctx, int(r["id"]))
        if m["model_type"] not in allowed_types:
            continue
        m["_functions"] = m.get("functions") or []
        models.append(m)
    ordered: list[dict[str, Any]] = []
    seen: set[int] = set()

    def add(m: dict[str, Any] | None) -> None:
        if m and m["id"] not in seen:
            seen.add(m["id"])
            ordered.append(m)

    # Priority when models conflict: explicit function route > user-configured models > built-in local models.
    # Within each group: models bound to this function -> default chat model -> other same-type models.
    routed = routes.get(function_name)
    if routed:
        for m in models:
            if m["id"] == routed:
                add(m)
    configured = [m for m in models if m.get("provider") != local_ai.LOCAL_PROVIDER]
    local_builtin = [m for m in models if m.get("provider") == local_ai.LOCAL_PROVIDER]
    for group in (configured, local_builtin):
        for m in group:
            if function_name in m["_functions"]:
                add(m)
        for m in group:
            if m["is_default"] and m["model_type"] in CHAT_MODEL_TYPES:
                add(m)
        for m in group:
            add(m)
    return ordered


def _headers(model: dict[str, Any]) -> dict[str, str]:
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if model.get("api_key"):
        headers["Authorization"] = f"Bearer {model['api_key']}"
    extra = model.get("params", {}).get("extra_headers")
    if isinstance(extra, dict):
        for k, v in extra.items():
            if isinstance(k, str) and isinstance(v, str) and k.lower() not in {"host", "content-length"}:
                headers[k] = v
    return headers


def _chat_body(model: dict[str, Any], messages: list[dict[str, Any]], **overrides: Any) -> dict[str, Any]:
    params = model.get("params") or {}
    body: dict[str, Any] = {"model": model["model_id"], "messages": messages}
    if params.get("temperature") is not None:
        body["temperature"] = float(params["temperature"])
    if params.get("max_tokens") is not None:
        body["max_tokens"] = int(params["max_tokens"])
    if params.get("top_p") is not None:
        body["top_p"] = float(params["top_p"])
    # Ark seed models default to deep thinking, which can exhaust max_tokens or exceed request
    # timeouts on long summarization prompts. Disable it by default for Volcengine; a model
    # config can override via params.thinking = {"type": "enabled"}.
    is_volc = model.get("provider") == "volcengine" or "volces.com" in str(model.get("base_url", ""))
    if params.get("thinking") is not None:
        body["thinking"] = params["thinking"]
    elif is_volc:
        body["thinking"] = {"type": "disabled"}
    if params.get("reasoning_effort") is not None:
        body["reasoning_effort"] = params["reasoning_effort"]
    for key in ("temperature", "max_tokens", "top_p", "response_format", "tools", "tool_choice", "stream", "thinking", "reasoning_effort"):
        if overrides.get(key) is not None:
            body[key] = overrides[key]
    return body


async def _post_json(ctx: Any, url: str, headers: dict[str, str], body: dict[str, Any], timeout: float) -> dict[str, Any]:
    try:
        resp = await safe_request(ctx, "POST", url, headers=headers, json_body=body, timeout=timeout, max_bytes=4_000_000)
    except URLNotAllowed as exc:
        raise ModelError(f"请求被安全策略拦截：{exc}", code="url_blocked", status=400) from exc
    except httpx.TimeoutException as exc:
        raise ModelError("模型接口请求超时，请检查网络或延长超时时间。", code="timeout", status=504) from exc
    except httpx.HTTPError as exc:
        raise ModelError(f"无法连接模型接口：{type(exc).__name__}", code="network_error", status=502) from exc
    except ValueError as exc:
        raise ModelError(f"模型接口响应异常：{exc}", code="bad_response", status=502) from exc
    if resp.status_code >= 400:
        detail = resp.text[:300]
        try:
            parsed = resp.json()
            detail = parsed.get("error", {}).get("message") or parsed.get("message") or detail
        except Exception:
            pass
        raise ModelError(
            f"模型接口返回 HTTP {resp.status_code}：{_sanitize(str(detail), headers.get('Authorization', '').replace('Bearer ', ''))}",
            code="upstream_error", status=502,
        )
    try:
        data = resp.json()
    except ValueError as exc:
        raise ModelError("模型接口返回的不是合法 JSON", code="bad_response", status=502) from exc
    if not isinstance(data, dict):
        raise ModelError("模型接口响应结构异常", code="bad_response", status=502)
    return data


def _extract_content(data: dict[str, Any]) -> str:
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        raise ModelError("模型响应缺少 choices 字段", code="bad_response", status=502)
    message = choices[0].get("message") or {}
    content = message.get("content")
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                parts.append(part["text"])
        content = "".join(parts)
    if not isinstance(content, str) or not content.strip():
        raise ModelError("模型返回了空内容", code="empty_response", status=502)
    return content.strip()


async def chat_completion(
    ctx: Any, model: dict[str, Any], messages: list[dict[str, Any]], *, timeout: float | None = None, **overrides: Any
) -> str:
    params = model.get("params") or {}
    eff_timeout = float(timeout or params.get("timeout_sec") or 90)
    if model.get("provider") == local_ai.LOCAL_PROVIDER:
        # Built-in local models use the fixed loopback gateway adapter (no user-supplied URL).
        max_tokens = int(overrides.get("max_tokens") or params.get("max_tokens") or 1024)
        temperature = float(overrides["temperature"]) if overrides.get("temperature") is not None else float(params.get("temperature", 0.3))
        try:
            result = await local_ai.chat(ctx, model["model_id"], messages, max_tokens=max_tokens, temperature=temperature, timeout=eff_timeout)
        except local_ai.LocalAIError as exc:
            raise ModelError(str(exc), code=exc.code, status=exc.status) from exc
        return result["content"]
    base = model["base_url"].rstrip("/")
    url = f"{base}/chat/completions"
    body = _chat_body(model, messages, **overrides)
    data = await _post_json(ctx, url, _headers(model), body, eff_timeout)
    return _extract_content(data)


async def chat_with_fallback(ctx: Any, function_name: str, messages: list[dict[str, Any]], **overrides: Any) -> dict[str, Any]:
    candidates = resolve_models(ctx, function_name)
    if not candidates:
        raise ModelNotConfigured()
    attempts: list[dict[str, Any]] = []
    for model in candidates:
        started = time.perf_counter()
        try:
            content = await chat_completion(ctx, model, messages, **overrides)
            attempts.append({"model_id": model["id"], "name": model["name"], "ok": True})
            return {
                "content": content,
                "model_id": model["id"],
                "model_name": model["name"],
                "upstream_model": model["model_id"],
                "attempts": attempts,
                "elapsed_ms": int((time.perf_counter() - started) * 1000),
            }
        except ModelError as exc:
            attempts.append({"model_id": model["id"], "name": model["name"], "ok": False, "error": str(exc)})
            logger.warning("Model %s failed for %s: %s", model["id"], function_name, exc)
    raise ModelError(f"所有已启用模型均调用失败：{attempts[-1]['error']}", code="all_models_failed", status=502)


def extract_json(text: str) -> Any:
    """Extract a JSON object/array from a model response, tolerating code fences."""
    if not text:
        raise ValueError("empty model output")
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass
    starts = [i for i in (cleaned.find("{"), cleaned.find("[")) if i >= 0]
    if not starts:
        raise ValueError("no JSON found in model output")
    start = min(starts)
    opening = cleaned[start]
    closing = "}" if opening == "{" else "]"
    depth = 0
    in_string = False
    escape = False
    for idx in range(start, len(cleaned)):
        ch = cleaned[idx]
        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == opening:
            depth += 1
        elif ch == closing:
            depth -= 1
            if depth == 0:
                return json.loads(cleaned[start: idx + 1])
    raise ValueError("unbalanced JSON in model output")


async def test_model_connection(ctx: Any, model_pk: int) -> dict[str, Any]:
    model = _decrypt_model(ctx, model_pk)
    started = time.perf_counter()
    ok = False
    message = ""
    http_status: int | None = None
    if model.get("provider") == local_ai.LOCAL_PROVIDER:
        status = await local_ai.health(ctx, force=True)
        http_status = 200 if status.get("available") else None
        if not status.get("available"):
            message = status.get("error") or "本地 AI 网关不可用"
        elif model["model_id"] not in (status.get("models") or []):
            message = f"本地 AI 网关在线，但未发现模型 {model['model_id']}"
        else:
            ok = True
            message = f"本地 AI 网关在线（{local_ai.LOCAL_GATEWAY_LABEL}），已发现 {model['model_id']}。"
        elapsed = int((time.perf_counter() - started) * 1000)
        _record_test(ctx, model_pk, "ok" if ok else "failed", message, http_status)
        return {"ok": ok, "message": message, "latency_ms": elapsed, "http_status": http_status}
    try:
        url = f"{model['base_url'].rstrip('/')}/models"
        resp = await safe_request(ctx, "GET", url, headers=_headers(model), timeout=20, max_bytes=1_000_000)
        http_status = resp.status_code
        if resp.status_code < 400:
            data = resp.json()
            names = [m.get("id", "") for m in data.get("data", []) if isinstance(m, dict)]
            if names and model["model_id"] not in names:
                message = f"连接成功，但模型列表中未发现 {model['model_id']}（接口返回 {len(names)} 个模型）"
            else:
                message = "连接成功，接口鉴权通过。"
            ok = True
        elif resp.status_code in (404, 405):
            # Some compatible gateways do not expose /models; fall back to a minimal chat call.
            content = await chat_completion(ctx, model, [{"role": "user", "content": "只回复：ok"}], max_tokens=8, timeout=25)
            ok = True
            message = f"模型列表接口不可用，但对话调用成功：{content[:40]}"
        else:
            detail = resp.text[:200]
            try:
                parsed = resp.json()
                detail = parsed.get("error", {}).get("message") or parsed.get("message") or detail
            except Exception:
                pass
            message = f"HTTP {resp.status_code}：{_sanitize(str(detail), model.get('api_key', ''))}"
    except URLNotAllowed as exc:
        message = f"接口地址被安全策略拒绝：{exc}"
    except httpx.TimeoutException:
        message = "连接超时，请检查网络或接口地址。"
    except httpx.HTTPError as exc:
        message = f"网络错误：{type(exc).__name__}"
    except ModelError as exc:
        message = str(exc)
    elapsed = int((time.perf_counter() - started) * 1000)
    _record_test(ctx, model_pk, "ok" if ok else "failed", message, http_status)
    return {"ok": ok, "message": message, "latency_ms": elapsed, "http_status": http_status}


async def test_model_call(ctx: Any, model_pk: int) -> dict[str, Any]:
    model = _decrypt_model(ctx, model_pk)
    started = time.perf_counter()
    ok = False
    reply = ""
    message = ""
    try:
        reply = await chat_completion(
            ctx, model,
            [{"role": "system", "content": "你是连接测试助手。"}, {"role": "user", "content": "请只回复四个字：连接成功"}],
            max_tokens=32, timeout=30,
        )
        ok = True
        message = "调用成功"
    except ModelError as exc:
        message = str(exc)
    elapsed = int((time.perf_counter() - started) * 1000)
    _record_test(ctx, model_pk, "ok" if ok else "failed", message if not ok else f"调用成功：{reply[:60]}", None)
    return {"ok": ok, "reply": reply, "message": message, "latency_ms": elapsed}


def _record_test(ctx: Any, model_pk: int, status: str, message: str, http_status: int | None) -> None:
    conn = ctx.db.connect()
    try:
        conn.execute(
            "UPDATE models SET last_test_status = ?, last_test_at = ?, last_test_message = ? WHERE id = ?",
            (status, now_iso(), message[:300], model_pk),
        )
        conn.commit()
    finally:
        conn.close()


def _image_request(ctx: Any, model: dict[str, Any], prompt: str, ratio: str) -> bytes:
    base = model["base_url"].rstrip("/")
    url = f"{base}/images/generations"
    params = model.get("params") or {}
    size = str(params.get("image_size") or IMAGE_SIZES.get(ratio, "1024x1024"))
    body: dict[str, Any] = {"model": model["model_id"], "prompt": prompt, "n": 1, "size": size}
    if params.get("image_quality"):
        body["quality"] = params["image_quality"]
    return url, body  # type: ignore[return-value]


async def generate_image(ctx: Any, prompt: str, ratio: str = "1:1", style: str = "", reference_image: str | None = None) -> dict[str, Any]:
    candidates = resolve_models(ctx, "image_generation")
    if not candidates:
        raise ModelNotConfigured("尚未配置可用的图片生成模型，请前往“模型管理”添加类型为 image 的模型并启用。")
    if reference_image:
        local_candidates = [m for m in candidates if m.get("provider") == local_ai.LOCAL_PROVIDER]
        if not local_candidates:
            raise ModelError("参考图生图（图生图）当前仅支持内置本地 Tiny-SD 模型，请启用该模型或移除参考图。", code="reference_unsupported", status=422)
        candidates = local_candidates
    full_prompt = prompt.strip()
    if style:
        full_prompt = f"{full_prompt}，风格：{style}"
    full_prompt += "，高质量，构图完整，无文字水印"
    attempts: list[dict[str, Any]] = []
    last_error: ModelError | None = None
    for model in candidates:
        try:
            if model.get("provider") == local_ai.LOCAL_PROVIDER:
                params = model.get("params") or {}
                try:
                    local_result = await local_ai.generate_image(
                        ctx, full_prompt, size=str(params.get("image_size") or "512x512"),
                        reference_images=[reference_image] if reference_image else None, params=params,
                    )
                except local_ai.LocalAIError as exc:
                    raise ModelError(str(exc), code=exc.code, status=exc.status) from exc
                raw = local_result["raw"]
                try:
                    with Image.open(BytesIO(raw)) as img:
                        fmt = (img.format or "PNG").upper()
                        img.verify()
                except Exception as exc:
                    raise ModelError("本地图片模型返回的数据不是有效图片", code="bad_response", status=502) from exc
                ext = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}.get(fmt, "png")
                out_dir = ctx.uploads_dir / "generated"
                out_dir.mkdir(parents=True, exist_ok=True)
                filename = f"{uuid.uuid4().hex}.{ext}"
                (out_dir / filename).write_bytes(raw)
                return {
                    "file_path": f"/uploads/generated/{filename}", "revised_prompt": full_prompt,
                    "model_id": model["id"], "model_name": model["name"], "provider_model": model["model_id"],
                    "attempts": attempts,
                }
            url, body = _image_request(ctx, model, full_prompt, ratio)
            data = await _post_json(ctx, url, _headers(model), body, 120)
            items = data.get("data")
            if not isinstance(items, list) or not items:
                raise ModelError("图片接口未返回图片数据", code="bad_response", status=502)
            item = items[0]
            raw: bytes
            if isinstance(item, dict) and item.get("b64_json"):
                raw = base64.b64decode(item["b64_json"])
            elif isinstance(item, dict) and item.get("url"):
                img_resp = await safe_request(ctx, "GET", str(item["url"]), timeout=60, max_bytes=25_000_000)
                if img_resp.status_code >= 400:
                    raise ModelError(f"下载生成图片失败：HTTP {img_resp.status_code}", code="upstream_error", status=502)
                raw = img_resp.content
            else:
                raise ModelError("图片接口响应缺少 url 或 b64_json", code="bad_response", status=502)
            try:
                with Image.open(BytesIO(raw)) as img:
                    fmt = (img.format or "PNG").upper()
                    img.verify()
            except Exception as exc:
                raise ModelError("图片接口返回的数据不是有效图片", code="bad_response", status=502) from exc
            ext = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}.get(fmt, "png")
            out_dir = ctx.uploads_dir / "generated"
            out_dir.mkdir(parents=True, exist_ok=True)
            filename = f"{uuid.uuid4().hex}.{ext}"
            (out_dir / filename).write_bytes(raw)
            return {
                "file_path": f"/uploads/generated/{filename}",
                "revised_prompt": full_prompt,
                "model_id": model["id"],
                "model_name": model["name"],
                "provider_model": model["model_id"],
                "attempts": attempts,
            }
        except ModelError as exc:
            last_error = exc
            attempts.append({"model_id": model["id"], "name": model["name"], "ok": False, "error": str(exc)})
            logger.warning("Image model %s failed: %s", model["id"], exc)
        except (ValueError, OSError) as exc:
            last_error = ModelError(f"生成图片处理失败：{type(exc).__name__}", code="bad_response", status=502)
            attempts.append({"model_id": model["id"], "name": model["name"], "ok": False, "error": str(last_error)})
    raise last_error or ModelError("图片生成失败", code="all_models_failed", status=502)
