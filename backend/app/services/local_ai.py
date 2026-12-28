"""Built-in adapter for the local AI gateway on this machine.

The gateway is a trusted local service that listens on a fixed loopback address
(127.0.0.1:11436) and exposes OpenAI-style endpoints for:

* qwen3-1.7b            chat / reasoning
* qwen3-vl-2b           image & video understanding
* bge-small-zh-v1.5     embeddings (512-d)
* bge-reranker-base     reranking
* piper-huayan-medium   speech synthesis
* tiny-sd               text-to-image and reference-image editing

Security notes:
* Host and port are constants in this module. No user-supplied URL, hostname or
  port ever reaches the request layer, so this is not a general-purpose SSRF
  primitive. General model/webhook URLs still go through ``net.validate_public_url``
  which rejects loopback and private addresses.
* Redirects are disabled; response sizes, input sizes and inference timeouts are
  bounded.
"""
from __future__ import annotations

import json
import logging
import re
import time
from typing import Any

import httpx

from ..db import now_iso

logger = logging.getLogger(__name__)

# Fixed, trusted loopback endpoint of the local AI gateway (do not make configurable via user input).
LOCAL_GATEWAY_HOST = "127.0.0.1"
LOCAL_GATEWAY_PORT = 11436
LOCAL_GATEWAY_BASE = f"http://{LOCAL_GATEWAY_HOST}:{LOCAL_GATEWAY_PORT}"
LOCAL_GATEWAY_LABEL = f"{LOCAL_GATEWAY_BASE}/v1"
LOCAL_PROVIDER = "local-ai"
LOCAL_BASE_MARKER = "local-ai://gateway"

LOCAL_CHAT_MODEL = "qwen3-1.7b"
LOCAL_VISION_MODEL = "qwen3-vl-2b"
LOCAL_EMBED_MODEL = "bge-small-zh-v1.5"
LOCAL_RERANK_MODEL = "bge-reranker-base"
LOCAL_TTS_MODEL = "piper-huayan-medium"
LOCAL_IMAGE_MODEL = "tiny-sd"
LOCAL_GATEWAY_MODELS = [LOCAL_CHAT_MODEL, LOCAL_VISION_MODEL, LOCAL_EMBED_MODEL, LOCAL_RERANK_MODEL, LOCAL_TTS_MODEL, LOCAL_IMAGE_MODEL]

CHAT_FUNCTIONS = ["requirement_parsing", "deep_reasoning", "guide_generation", "summarization", "assistant"]

BUILTIN_MODEL_SPECS: list[dict[str, Any]] = [
    {
        "model_id": LOCAL_CHAT_MODEL, "name": "本地 Qwen3 1.7B（对话/推理）", "model_type": "reasoning",
        "functions": CHAT_FUNCTIONS, "params": {"temperature": 0.3, "max_tokens": 1024, "timeout_sec": 120},
        "priority": 5, "capability": "chat", "label": "文本对话 / 推理",
    },
    {
        "model_id": LOCAL_VISION_MODEL, "name": "本地 Qwen3-VL 2B（图文/视频理解）", "model_type": "multimodal",
        "functions": [], "params": {"temperature": 0.2, "max_tokens": 768, "timeout_sec": 300},
        "priority": 15, "capability": "vision", "label": "图片 / 视频理解",
    },
    {
        "model_id": LOCAL_IMAGE_MODEL, "name": "本地 Tiny-SD（图片生成/图生图）", "model_type": "image",
        "functions": ["image_generation"], "params": {"image_size": "512x512", "timeout_sec": 420},
        "priority": 5, "capability": "image", "label": "图片生成 / 参考图编辑",
    },
]

CAPABILITY_INFO: list[dict[str, Any]] = [
    {"model_id": LOCAL_CHAT_MODEL, "label": "文本对话 / 推理", "usage": "需求理解、攻略文案增强、目的地摘要、AI 对话助手", "in_app": True},
    {"model_id": LOCAL_VISION_MODEL, "label": "图片 / 视频理解", "usage": "AI 图片工坊「视觉理解」：识别照片/视频内容", "in_app": True},
    {"model_id": LOCAL_EMBED_MODEL, "label": "中文向量嵌入（512 维）", "usage": "知识库「本地 BGE 深度检索」（在知识库页手动开启，约 15-45 秒）", "in_app": True},
    {"model_id": LOCAL_RERANK_MODEL, "label": "检索结果重排", "usage": "知识库深度检索结果二次重排", "in_app": True},
    {"model_id": LOCAL_TTS_MODEL, "label": "中文语音合成（华颜）", "usage": "每日行程「语音导览」MP3", "in_app": True},
    {"model_id": LOCAL_IMAGE_MODEL, "label": "图片生成 / 图生图", "usage": "AI 图片工坊：512×512 生图与参考图编辑", "in_app": True},
]


class LocalAIError(RuntimeError):
    def __init__(self, message: str, *, code: str = "local_ai_error", status: int = 503):
        super().__init__(message)
        self.code = code
        self.status = status


def _upstream_message(resp: httpx.Response) -> str:
    detail = ""
    try:
        data = resp.json()
        err = data.get("error")
        if isinstance(err, dict):
            detail = str(err.get("message") or err.get("code") or "")
        elif isinstance(err, str):
            detail = err
        if not detail:
            detail = str(data.get("message") or "")
    except ValueError:
        detail = resp.text[:300]
    detail = detail.strip() or resp.text[:300].strip()
    return detail[:500]


def _ensure_enabled(ctx: Any, action: str) -> None:
    """Refuse built-in local model calls when the deployment disables them (e.g. cloud Web)."""
    if not getattr(ctx, "local_ai_enabled", True):
        raise LocalAIError(
            f"当前部署未启用内置本地模型，无法{action}。内置本地模型（Piper 语音合成、Qwen3-VL 图文理解、"
            "Tiny-SD 生图、BGE 检索）仅在桌面版本机 AI 网关可用；云端部署请在「模型管理」配置云端模型。",
            code="local_ai_disabled", status=503,
        )


async def _request(
    ctx: Any, method: str, path: str, *, json_body: Any = None, timeout: float = 30.0, max_bytes: int = 8_000_000
) -> httpx.Response:
    """Call the fixed built-in gateway endpoint. Redirects are never followed."""
    _ensure_enabled(ctx, "调用内置本地模型")
    url = LOCAL_GATEWAY_BASE + path
    transport = getattr(ctx, "local_ai_transport", None)
    kwargs: dict[str, Any] = {"timeout": httpx.Timeout(timeout, connect=2.0), "follow_redirects": False}
    if transport is not None:
        kwargs["transport"] = transport
    try:
        async with httpx.AsyncClient(**kwargs) as client:
            async with client.stream(method, url, json=json_body) as resp:
                chunks: list[bytes] = []
                total = 0
                async for chunk in resp.aiter_bytes():
                    total += len(chunk)
                    if total > max_bytes:
                        raise LocalAIError("本地模型返回内容超过体积上限", code="response_too_large", status=502)
                    chunks.append(chunk)
                return httpx.Response(
                    status_code=resp.status_code, headers=resp.headers, content=b"".join(chunks), request=resp.request
                )
    except LocalAIError:
        raise
    except httpx.TimeoutException as exc:
        raise LocalAIError("本地模型推理超时，请稍后重试或缩短输入内容。", code="local_ai_timeout", status=504) from exc
    except httpx.HTTPError as exc:
        raise LocalAIError(
            f"无法连接本地 AI 网关（{LOCAL_GATEWAY_LABEL}）。请确认本机本地模型服务已启动（监听端口 {LOCAL_GATEWAY_PORT}）。",
            code="local_ai_unavailable", status=503,
        ) from exc


def _ensure_ok(resp: httpx.Response, action: str) -> None:
    if resp.status_code < 400:
        return
    detail = _upstream_message(resp)
    raise LocalAIError(f"本地模型{action}失败（HTTP {resp.status_code}）：{detail}", code="local_model_error", status=502)


async def health(ctx: Any, *, timeout: float = 2.0, force: bool = False, ttl: float = 15.0) -> dict[str, Any]:
    """Return gateway availability. Responses are cached for ``ttl`` seconds per app context."""
    if not getattr(ctx, "local_ai_enabled", True):
        return {
            "available": False, "gateway": LOCAL_GATEWAY_LABEL, "service": "",
            "models": [], "model_count": 0, "checked_at": now_iso(),
            "error": "当前部署未启用内置本地模型（云端 Web 部署默认关闭）",
        }
    now = time.monotonic()
    cache = getattr(ctx, "_local_ai_health_cache", None)
    if not force and cache and now - cache[0] < ttl:
        return dict(cache[1])
    result: dict[str, Any]
    try:
        resp = await _request(ctx, "GET", "/health", timeout=timeout, max_bytes=200_000)
        if resp.status_code == 200:
            data = resp.json()
            models = [str(m) for m in (data.get("models") or []) if isinstance(m, str)]
            result = {
                "available": True, "gateway": LOCAL_GATEWAY_LABEL, "service": str(data.get("service", "local-ai")),
                "models": models, "model_count": len(models), "checked_at": now_iso(), "error": "",
            }
        else:
            result = {
                "available": False, "gateway": LOCAL_GATEWAY_LABEL, "service": "",
                "models": [], "model_count": 0, "checked_at": now_iso(),
                "error": f"本地 AI 网关返回 HTTP {resp.status_code}",
            }
    except LocalAIError as exc:
        result = {
            "available": False, "gateway": LOCAL_GATEWAY_LABEL, "service": "",
            "models": [], "model_count": 0, "checked_at": now_iso(), "error": str(exc),
        }
    try:
        ctx._local_ai_health_cache = (now, dict(result))
    except Exception:
        pass
    return result


def normalize_default_chat_model(ctx: Any) -> None:
    """Keep the default chat model consistent with the priority rule.

    An enabled user-configured chat model takes precedence over built-in local models:
    if the current default is a local model (or disabled/missing) and any configured chat
    model is enabled, the configured model becomes the default (priority ASC, id ASC).
    Built-in Qwen3 1.7B is only used as default when no configured chat model is enabled.
    """
    chat_types = ("chat", "reasoning", "multimodal")
    conn = ctx.db.connect()
    try:
        rows = conn.execute("SELECT id, provider, model_id, model_type, enabled, is_default, priority FROM models").fetchall()
        enabled_chat = [r for r in rows if r["enabled"] and r["model_type"] in chat_types]
        current = [r for r in enabled_chat if r["is_default"]]
        configured = sorted((r for r in enabled_chat if r["provider"] != LOCAL_PROVIDER), key=lambda r: (r["priority"], r["id"]))
        if configured:
            if len(current) == 1 and current[0]["provider"] != LOCAL_PROVIDER:
                return  # keep the user's configured default
            target = configured[0]
        else:
            if len(current) == 1:
                return  # keep the existing enabled local default
            target = next(
                (r for r in sorted(enabled_chat, key=lambda r: (r["priority"], r["id"]))
                 if r["provider"] == LOCAL_PROVIDER and r["model_id"] == LOCAL_CHAT_MODEL),
                None,
            )
        if not target:
            return
        conn.execute("UPDATE models SET is_default = 0")
        conn.execute("UPDATE models SET is_default = 1 WHERE id = ?", (target["id"],))
        conn.commit()
    finally:
        conn.close()


async def sync_builtin_models(ctx: Any, *, force: bool = False) -> dict[str, Any]:
    """Probe the gateway, register built-in model rows (idempotent) and normalize the default chat model.

    Disabled/deleted state is not overridden for existing rows: the sync only inserts
    missing built-in models. User-configured chat models keep priority over built-in local
    models for the default chat model (see normalize_default_chat_model).
    """
    status = await health(ctx, force=force)
    if status.get("available"):
        gateway_models = set(status["models"])
        now = now_iso()
        conn = ctx.db.connect()
        try:
            for spec in BUILTIN_MODEL_SPECS:
                if spec["model_id"] not in gateway_models:
                    continue
                existing = conn.execute(
                    "SELECT id FROM models WHERE provider = ? AND model_id = ?", (LOCAL_PROVIDER, spec["model_id"])
                ).fetchone()
                if existing:
                    continue
                conn.execute(
                    """
                    INSERT INTO models (name, provider, base_url, api_key_enc, model_id, model_type, functions,
                                        params, enabled, is_default, priority, created_at, updated_at)
                    VALUES (?, ?, ?, '', ?, ?, ?, ?, 1, 0, ?, ?, ?)
                    """,
                    (
                        spec["name"], LOCAL_PROVIDER, LOCAL_BASE_MARKER, spec["model_id"], spec["model_type"],
                        json.dumps(spec["functions"], ensure_ascii=False),
                        json.dumps(spec["params"], ensure_ascii=False),
                        spec["priority"], now, now,
                    ),
                )
            conn.commit()
        finally:
            conn.close()
    normalize_default_chat_model(ctx)
    return status


async def chat(
    ctx: Any, model: str, messages: list[dict[str, Any]], *, max_tokens: int = 1024, temperature: float = 0.3, timeout: float = 120.0
) -> dict[str, Any]:
    body = {"model": model, "messages": messages, "max_tokens": int(max_tokens), "temperature": float(temperature)}
    resp = await _request(ctx, "POST", "/v1/chat/completions", json_body=body, timeout=timeout, max_bytes=8_000_000)
    _ensure_ok(resp, "对话推理")
    try:
        data = resp.json()
        choices = data.get("choices") or []
        message = (choices[0].get("message") or {}) if choices else {}
        content = message.get("content")
        if isinstance(content, list):
            content = "".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
        content = str(content or "").strip()
    except (ValueError, AttributeError, IndexError, TypeError) as exc:
        raise LocalAIError("本地模型返回了无法解析的响应", code="bad_response", status=502) from exc
    content = re.sub(r"<think>.*?</think>", "", content, flags=re.S).strip()
    if not content:
        raise LocalAIError("本地模型返回了空内容", code="empty_response", status=502)
    return {"content": content, "model": str(data.get("model") or model), "usage": data.get("usage") or {}}


async def vision(
    ctx: Any, prompt: str, *, image_data_url: str | None = None, video_data_url: str | None = None,
    model: str = LOCAL_VISION_MODEL, max_tokens: int = 768, timeout: float = 300.0,
) -> dict[str, Any]:
    _ensure_enabled(ctx, "进行图片/视频理解")
    parts: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    if image_data_url:
        parts.append({"type": "image_url", "image_url": {"url": image_data_url}})
    elif video_data_url:
        parts.append({"type": "video_url", "video_url": {"url": video_data_url}})
    messages = [{"role": "user", "content": parts}]
    return await chat(ctx, model, messages, max_tokens=max_tokens, temperature=0.2, timeout=timeout)


async def embeddings(ctx: Any, texts: list[str], *, model: str = LOCAL_EMBED_MODEL, timeout: float = 180.0) -> list[list[float]]:
    clean = [str(t).strip() for t in texts]
    if not clean or any(not t for t in clean):
        raise LocalAIError("向量输入不能为空", code="invalid_input", status=422)
    resp = await _request(ctx, "POST", "/v1/embeddings", json_body={"model": model, "input": clean}, timeout=timeout, max_bytes=16_000_000)
    _ensure_ok(resp, "向量嵌入")
    try:
        items = sorted(resp.json().get("data") or [], key=lambda x: int(x.get("index", 0)))
        vectors = [[float(v) for v in item["embedding"]] for item in items]
    except (ValueError, KeyError, TypeError) as exc:
        raise LocalAIError("本地嵌入模型返回格式异常", code="bad_response", status=502) from exc
    if len(vectors) != len(clean) or not vectors or not vectors[0]:
        raise LocalAIError("本地嵌入模型返回的向量数量不匹配", code="bad_response", status=502)
    return vectors


async def rerank(ctx: Any, query: str, documents: list[str], *, model: str = LOCAL_RERANK_MODEL, top_n: int | None = None, timeout: float = 120.0) -> list[dict[str, Any]]:
    if not query.strip() or not documents:
        return []
    body: dict[str, Any] = {"model": model, "query": query, "documents": documents}
    if top_n:
        body["top_n"] = int(top_n)
    resp = await _request(ctx, "POST", "/v1/rerank", json_body=body, timeout=timeout, max_bytes=4_000_000)
    _ensure_ok(resp, "结果重排")
    try:
        items = resp.json().get("results") or []
        return [{"index": int(r["index"]), "score": float(r.get("relevance_score", 0.0))} for r in items if isinstance(r, dict)]
    except (ValueError, KeyError, TypeError) as exc:
        raise LocalAIError("本地重排模型返回格式异常", code="bad_response", status=502) from exc


async def speech(ctx: Any, text: str, *, speed: float = 1.0, response_format: str = "mp3", timeout: float = 150.0) -> dict[str, Any]:
    clean = str(text or "").strip()
    if not clean:
        raise LocalAIError("语音文本不能为空", code="invalid_input", status=422)
    _ensure_enabled(ctx, "合成语音导览")
    if len(clean) > 1500:
        clean = clean[:1500]
    fmt = response_format if response_format in ("mp3", "opus", "wav", "pcm") else "mp3"
    body = {
        "model": LOCAL_TTS_MODEL, "input": clean, "voice": "huayan",
        "response_format": fmt, "speed": max(0.5, min(float(speed or 1.0), 2.0)),
    }
    resp = await _request(ctx, "POST", "/v1/audio/speech", json_body=body, timeout=timeout, max_bytes=32_000_000)
    _ensure_ok(resp, "语音合成")
    if not resp.content:
        raise LocalAIError("本地语音模型返回了空音频", code="bad_response", status=502)
    content_type = {"mp3": "audio/mpeg", "opus": "audio/ogg", "wav": "audio/wav", "pcm": "application/octet-stream"}.get(fmt, "audio/mpeg")
    return {"audio": resp.content, "content_type": content_type, "model": LOCAL_TTS_MODEL, "voice": "huayan"}


def _normalize_local_size(size: str | None, params: dict[str, Any] | None = None) -> str:
    params = params or {}
    raw = str(params.get("image_size") or size or "512x512").strip().lower()
    match = re.match(r"^(\d{2,4})\s*x\s*(\d{2,4})$", raw)
    width, height = (512, 512)
    if match:
        width = max(128, min(1024, int(match.group(1))))
        height = max(128, min(1024, int(match.group(2))))
    return f"{width}x{height}"


async def generate_image(
    ctx: Any, prompt: str, *, size: str = "512x512", reference_images: list[str] | None = None,
    params: dict[str, Any] | None = None, timeout: float | None = None,
) -> dict[str, Any]:
    clean_prompt = str(prompt or "").strip()
    if not clean_prompt:
        raise LocalAIError("图片提示词不能为空", code="invalid_input", status=422)
    _ensure_enabled(ctx, "生成图片")
    eff_timeout = float(timeout or (params or {}).get("timeout_sec") or 420.0)
    body: dict[str, Any] = {
        "model": LOCAL_IMAGE_MODEL, "prompt": clean_prompt[:1800], "size": _normalize_local_size(size, params), "n": 1,
    }
    refs = [r for r in (reference_images or []) if isinstance(r, str) and r.startswith("data:image/")][:1]
    if refs:
        body["reference_images"] = refs
    resp = await _request(ctx, "POST", "/v1/images/generations", json_body=body, timeout=eff_timeout, max_bytes=32_000_000)
    _ensure_ok(resp, "图片生成")
    try:
        items = resp.json().get("data") or []
        encoded = str(items[0].get("b64_json") or "")
        if not encoded:
            raise ValueError("empty image data")
        import base64

        raw = base64.b64decode(encoded)
    except (ValueError, IndexError, KeyError, TypeError) as exc:
        raise LocalAIError("本地图片模型返回格式异常", code="bad_response", status=502) from exc
    if not raw:
        raise LocalAIError("本地图片模型返回了空图片", code="bad_response", status=502)
    return {"raw": raw, "model": LOCAL_IMAGE_MODEL, "size": body["size"], "used_reference": bool(refs)}
