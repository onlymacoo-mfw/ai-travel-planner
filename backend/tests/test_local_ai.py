from __future__ import annotations

import base64
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.services import llm
from tests.helpers import create_trip, png_bytes, register

LOCAL_MODELS = ["qwen3-1.7b", "qwen3-vl-2b", "bge-small-zh-v1.5", "bge-reranker-base", "piper-huayan-medium", "tiny-sd"]


def _data_url(mime: str, data: bytes) -> str:
    return f"data:{mime};base64," + base64.b64encode(data).decode("ascii")


def make_handler(state: dict):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "127.0.0.1" and request.url.port == 11436
        path = request.url.path
        body = {}
        if request.content:
            try:
                body = json.loads(request.content.decode("utf-8"))
            except Exception:
                body = {}
        state.setdefault("requests", []).append({"path": path, "method": request.method, "body": body})
        if state.get("offline"):
            raise httpx.ConnectError("simulated offline", request=request)
        if path == "/health":
            return httpx.Response(200, json={"ok": True, "service": "creova-local-ai", "models": LOCAL_MODELS})
        if path == "/v1/models":
            return httpx.Response(200, json={"object": "list", "data": [{"id": m, "object": "model"} for m in LOCAL_MODELS]})
        if path == "/v1/chat/completions":
            model = body.get("model")
            messages = body.get("messages") or []
            all_text = json.dumps(messages, ensure_ascii=False)
            content: str
            if isinstance(messages[-1].get("content"), list):
                parts = messages[-1]["content"]
                types = [p.get("type") for p in parts if isinstance(p, dict)]
                if "video_url" in types:
                    content = "视频帧里是一片蓝色画面。"
                elif "image_url" in types:
                    content = "图片是以蓝色为主色的地图定位图标。"
                else:
                    content = "多模态文本回复"
            elif "只回复四个字" in all_text:
                content = "连接成功"
            elif "你好" in all_text:
                content = "你好，我是本地 Qwen3 模型"
            else:
                content = "本地模型回复"
            state["last_chat_model"] = model
            return httpx.Response(200, json={"model": model, "choices": [{"message": {"role": "assistant", "content": content}}], "usage": {"total_tokens": 10}})
        if path == "/v1/embeddings":
            assert body.get("model") == "bge-small-zh-v1.5"
            inputs = body.get("input") if isinstance(body.get("input"), list) else [body.get("input")]

            def vec(text: str) -> list[float]:
                t = str(text)
                if any(k in t for k in ("早餐", "葱包桧", "大马弄")):
                    return [1.0, 0.0, 0.0, 0.1]
                if "外滩" in t:
                    return [0.0, 1.0, 0.0, 0.1]
                if "父母" in t:
                    return [0.0, 0.0, 1.0, 0.1]
                if "杭州" in t or "本地" in t:
                    return [0.7, 0.1, 0.1, 0.1]
                return [0.1, 0.1, 0.1, 0.9]

            data = [{"object": "embedding", "index": i, "embedding": vec(t)} for i, t in enumerate(inputs)]
            state.setdefault("embedding_inputs", []).append(inputs)
            return httpx.Response(200, json={"object": "list", "model": body.get("model"), "data": data, "usage": {"prompt_tokens": 5, "total_tokens": 5}})
        if path == "/v1/rerank":
            if state.get("fail_rerank"):
                return httpx.Response(503, json={"error": {"message": "reranker unavailable", "code": "LOCAL_MODEL_FAILED"}})
            assert body.get("model") == "bge-reranker-base"
            docs = body.get("documents") or []
            order = sorted(range(len(docs)), key=lambda i: (0 if "大马弄" in docs[i] else 1, i))
            results = []
            for rank, idx in enumerate(order):
                score = 0.97 if "大马弄" in docs[idx] else 0.8 - rank * 0.1
                results.append({"index": idx, "relevance_score": max(0.01, score)})
            top_n = body.get("top_n")
            if isinstance(top_n, int):
                results = results[:top_n]
            return httpx.Response(200, json={"model": body.get("model"), "results": results, "usage": {"total_tokens": 12}})
        if path == "/v1/audio/speech":
            assert body.get("model") == "piper-huayan-medium"
            state["last_speech_text"] = body.get("input", "")
            return httpx.Response(200, content=b"ID3" + b"fake-mp3-audio" * 20, headers={"Content-Type": "audio/mpeg"})
        if path == "/v1/images/generations":
            state.setdefault("image_bodies", []).append(body)
            assert body.get("model") == "tiny-sd"
            if body.get("reference_images") and state.get("fail_reference"):
                return httpx.Response(503, json={"error": {"message": "reference failed"}})
            raw = png_bytes(32, 32)
            return httpx.Response(200, json={"created": 1, "data": [{"b64_json": base64.b64encode(raw).decode("ascii")}]})
        return httpx.Response(404, json={"error": {"message": "route not found"}})

    return handler


@pytest.fixture
def local_app(tmp_path, monkeypatch):
    state: dict = {}
    transport = httpx.MockTransport(make_handler(state))
    application = create_app(data_dir=tmp_path / "localdata", seed=True, local_ai_transport=transport, enable_local_ai=True)
    with TestClient(application) as c:
        data = register(c, "localadmin", "Admin12345", "本地测试管理员")
        yield c, {"Authorization": f"Bearer {data['token']}"}, state


def test_local_ai_autodiscovery_models_chat_and_default(local_app):
    client, headers, state = local_app
    res = client.get("/api/models", headers=headers)
    assert res.status_code == 200
    models = res.json()["models"]
    local_models = [m for m in models if m["provider"] == "local-ai"]
    assert {m["model_id"] for m in local_models} == {"qwen3-1.7b", "qwen3-vl-2b", "tiny-sd"}
    for m in local_models:
        assert m["enabled"] is True and m["has_api_key"] is False and m["base_url"] == "local-ai://gateway"
    qwen = next(m for m in local_models if m["model_id"] == "qwen3-1.7b")
    assert qwen["is_default"] is True and set(qwen["functions"]) == {"requirement_parsing", "deep_reasoning", "guide_generation", "summarization", "assistant"}
    tiny = next(m for m in local_models if m["model_id"] == "tiny-sd")
    assert tiny["model_type"] == "image" and tiny["params"]["image_size"] == "512x512"

    status = client.get("/api/local-ai/status", headers=headers).json()
    assert status["available"] is True and status["gateway"] == "http://127.0.0.1:11436/v1"
    assert len(status["capabilities"]) == 6 and all(c["present_in_gateway"] for c in status["capabilities"])
    assert sum(1 for c in status["capabilities"] if c["registered_model_id"]) == 3
    assert "在线" in status["hint"]

    ai_status = client.get("/api/ai/status", headers=headers).json()
    assert ai_status["chat_ready"] is True and ai_status["image_ready"] is True and ai_status["local_ai_available"] is True

    conn = client.post(f"/api/models/{qwen['id']}/test-connection", headers=headers).json()
    assert conn["ok"] is True and "本地 AI 网关在线" in conn["message"]
    call = client.post(f"/api/models/{qwen['id']}/test-call", headers=headers).json()
    assert call["ok"] is True and call["reply"] == "连接成功"

    # standalone assistant uses built-in Qwen3 via the local gateway
    r = client.post("/api/ai/assistant", headers=headers, json={"message": "你好，介绍一下你自己"})
    assert r.status_code == 200, r.text
    data = r.json()
    assert "本地 Qwen3" in data["reply"] and "本地 Qwen3 1.7B" in (data["model"] or "")
    assert state["last_chat_model"] == "qwen3-1.7b"

    # trip-context assistant: small local models may answer a pure question in plain text instead of JSON
    trip = create_trip(client, headers, prompt="去杭州玩三天，预算每人1500元，节奏轻松")
    r = client.post("/api/ai/assistant", headers=headers, json={"trip_id": trip["id"], "message": "这个行程一共几天？"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["reply"] == "本地模型回复" and body["applied_actions"] == [] and body["changed"] is False
    assert "本地 Qwen3 1.7B" in (body["model"] or "")
    # ...but plain text for a modification request is never trusted (no claimed change without actions)
    r2 = client.post("/api/ai/assistant", headers=headers, json={"trip_id": trip["id"], "message": "把第三天下午的博物馆改成一个更安静的公园"})
    assert r2.status_code == 200, r2.text
    body2 = r2.json()
    assert "我可以帮你查询行程" in body2["reply"] and body2["applied_actions"] == [] and body2["changed"] is False

    # built-in models cannot be created manually, deleted, or pointed elsewhere
    assert client.post("/api/models", headers=headers, json={
        "name": "伪造本地模型", "provider": "local-ai", "base_url": "local-ai://gateway", "model_id": "evil",
    }).status_code == 422
    assert client.delete(f"/api/models/{qwen['id']}", headers=headers).status_code == 422
    upd = client.put(f"/api/models/{qwen['id']}", headers=headers, json={"base_url": "http://127.0.0.1:9999/v1", "model_id": "other", "provider": "custom", "name": "仍为内置", "priority": 7})
    assert upd.status_code == 200
    saved = upd.json()["model"]
    assert saved["provider"] == "local-ai" and saved["base_url"] == "local-ai://gateway" and saved["model_id"] == "qwen3-1.7b" and saved["priority"] == 7
    # disabling preserves state across a forced refresh (refresh does not re-enable or duplicate)
    client.put(f"/api/models/{qwen['id']}", headers=headers, json={"enabled": False})
    refreshed = client.post("/api/local-ai/refresh", headers=headers).json()
    assert refreshed["available"] is True
    models2 = client.get("/api/models", headers=headers).json()["models"]
    q2 = next(m for m in models2 if m["model_id"] == "qwen3-1.7b" and m["provider"] == "local-ai")
    assert q2["enabled"] is False
    assert len([m for m in models2 if m["provider"] == "local-ai"]) == 3


def test_local_ai_image_generation_and_reference_edit(local_app):
    client, headers, state = local_app
    r = client.post("/api/media/generate", headers=headers, json={"prompt": "杭州西湖清晨旅行海报", "style": "国潮海报", "ratio": "16:9"})
    assert r.status_code == 200, r.text
    asset = r.json()["asset"]
    assert asset["provider_model"] == "tiny-sd" and asset["file_path"].startswith("/uploads/generated/")
    body = state["image_bodies"][-1]
    assert body["size"] == "512x512" and "reference_images" not in body and "国潮海报" in body["prompt"]
    assert client.get(asset["file_path"]).content.startswith(b"\x89PNG")

    # reference-image editing (img2img) is accepted and forwarded as reference_images
    ref = _data_url("image/png", png_bytes(24, 24, "orange"))
    r2 = client.post("/api/media/generate", headers=headers, json={"prompt": "把参考图改成水彩风格", "ratio": "1:1", "reference_image": ref})
    assert r2.status_code == 200, r2.text
    body2 = state["image_bodies"][-1]
    assert isinstance(body2.get("reference_images"), list) and body2["reference_images"][0] == ref

    # invalid reference data is rejected before calling the model
    count_before = len(state["image_bodies"])
    assert client.post("/api/media/generate", headers=headers, json={"prompt": "x", "reference_image": "not-a-data-url"}).status_code == 422
    bad_b64 = "data:image/png;base64," + base64.b64encode(b"not an image").decode()
    assert client.post("/api/media/generate", headers=headers, json={"prompt": "x", "reference_image": bad_b64}).status_code == 422
    assert len(state["image_bodies"]) == count_before


def test_local_ai_vision_speech_audio_guide_and_bge_knowledge(local_app, fake_weather):
    client, headers, state = local_app
    # --- vision (image) ---
    img = _data_url("image/png", png_bytes(32, 32, "blue"))
    r = client.post("/api/ai/vision", headers=headers, json={"prompt": "描述这张图片", "image_data_url": img})
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["model"] == "qwen3-vl-2b" and "蓝色" in v["reply"] and v["kind"] == "image"
    sent = state["requests"][-1]["body"]["messages"][0]["content"]
    assert any(p.get("type") == "image_url" and p["image_url"]["url"] == img for p in sent)
    # --- vision (video) ---
    vid = _data_url("video/mp4", b"\x00\x00\x00\x18ftypmp42" + b"0" * 200)
    r = client.post("/api/ai/vision", headers=headers, json={"video_data_url": vid})
    assert r.status_code == 200, r.text
    assert r.json()["kind"] == "video" and "视频" in r.json()["reply"]
    sent = state["requests"][-1]["body"]["messages"][0]["content"]
    assert any(p.get("type") == "video_url" for p in sent)
    # validation
    assert client.post("/api/ai/vision", headers=headers, json={"image_data_url": img, "video_data_url": vid}).status_code == 422
    assert client.post("/api/ai/vision", headers=headers, json={"image_data_url": base64.b64encode(png_bytes()).decode()}).status_code == 422
    assert client.post("/api/ai/vision", headers=headers, json={}).status_code == 422

    # --- generic TTS ---
    r = client.post("/api/ai/speech", headers=headers, json={"text": "欢迎使用 AI 智能旅游规划", "speed": 1.1})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("audio/mpeg") and r.content.startswith(b"ID3") and len(r.content) > 100
    assert r.headers.get("x-tts-model") in (None, "piper-huayan-medium")
    assert state["last_speech_text"] == "欢迎使用 AI 智能旅游规划"
    assert client.post("/api/ai/speech", headers=headers, json={"text": ""}).status_code == 422

    # --- trip day audio guide ---
    trip = create_trip(client, headers, prompt="去杭州玩三天，预算每人1500元，节奏轻松")
    tid = trip["id"]
    plan_id = trip["plans"][0]["id"]
    r = client.post(f"/api/trips/{tid}/plans/{plan_id}/audio-guide", headers=headers, json={"day": 1})
    assert r.status_code == 200, r.text
    assert r.content.startswith(b"ID3") and "audio" in r.headers["content-type"]
    narration = state["last_speech_text"]
    assert "第1天" in narration and "祝您旅途愉快" in narration and len(narration) > 40
    r2 = client.post(f"/api/trips/{tid}/plans/{plan_id}/audio-guide", headers=headers, json={"day": 1, "text": "自定义语音导览内容"})
    assert r2.status_code == 200 and state["last_speech_text"] == "自定义语音导览内容"
    assert client.post(f"/api/trips/{tid}/plans/{plan_id}/audio-guide", headers=headers, json={"day": 99}).status_code == 404

    # --- knowledge retrieval with local BGE embeddings + reranker ---
    client.post("/api/knowledge", headers=headers, json={"type": "restaurant", "title": "大马弄早餐街", "content": "本地人常去的早餐街，葱包桧和素烧鹅很地道。", "destination": "杭州", "tags": ["早餐", "本地"]})
    client.post("/api/knowledge", headers=headers, json={"type": "poi", "title": "上海外滩夜景", "content": "晚上七点亮灯，江边风大，人很多。", "destination": "上海", "tags": ["夜景"]})
    client.post("/api/knowledge", headers=headers, json={"type": "note", "title": "带父母出行经验", "content": "每天安排不超过两个景点，中午回酒店休息。", "destination": "", "tags": ["父母"]})
    # default search stays instant (hash vector); deep=true uses local BGE embeddings + reranker
    fast = client.get("/api/knowledge?q=杭州本地早餐", headers=headers).json()
    assert fast["retrieval"] == "local_hash_vector_cosine" and fast["local_ai_used"] is False
    res = client.get("/api/knowledge?q=杭州本地早餐&deep=true", headers=headers)
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["retrieval"] == "local_bge_embeddings_rerank" and data["local_ai_used"] is True and data["reranked"] is True
    assert data["dimension"] == 4 and data["items"][0]["title"] == "大马弄早餐街"
    assert data["items"][0]["score"] > 0.9
    # cached embeddings in the dedicated table
    conn = client.app.state.ctx.db.connect()
    try:
        cached = conn.execute("SELECT COUNT(*) AS c FROM knowledge_local_embeddings").fetchone()["c"]
    finally:
        conn.close()
    assert cached == 3
    # rerank failure degrades to vector order (still local BGE)
    state["fail_rerank"] = True
    res2 = client.get("/api/knowledge?q=杭州本地早餐&deep=true", headers=headers).json()
    assert res2["retrieval"] == "local_bge_embeddings" and res2["reranked"] is False
    assert res2["items"][0]["title"] == "大马弄早餐街"
    # deep=true with the gateway disabled falls back to hash vector and says so
    client.app.state.ctx.local_ai_enabled = False
    client.app.state.ctx._local_ai_health_cache = None
    fb = client.get("/api/knowledge?q=杭州本地早餐&deep=true", headers=headers).json()
    assert fb["retrieval"] == "local_hash_vector_cosine" and fb["local_ai_fallback"] is True
    client.app.state.ctx.local_ai_enabled = True
    client.app.state.ctx._local_ai_health_cache = None


def test_local_ai_offline_behaviour(tmp_path, monkeypatch, fake_weather):
    state: dict = {"offline": True}
    transport = httpx.MockTransport(make_handler(state))
    application = create_app(data_dir=tmp_path / "offline", seed=True, local_ai_transport=transport, enable_local_ai=True)
    with TestClient(application) as c:
        data = register(c, "offlineadmin", "Admin12345")
        h = {"Authorization": f"Bearer {data['token']}"}
        status = c.get("/api/local-ai/status", headers=h).json()
        assert status["available"] is False and "未检测到本地 AI 网关" in status["hint"]
        assert [m for m in c.get("/api/models", headers=h).json()["models"] if m["provider"] == "local-ai"] == []
        ai = c.get("/api/ai/status", headers=h).json()
        assert ai["chat_ready"] is False and ai["image_ready"] is False and ai["local_ai_available"] is False
        # local-only endpoints return clear 503 errors; no fake output
        r = c.post("/api/ai/speech", headers=h, json={"text": "你好"})
        assert r.status_code == 503 and r.json()["detail"]["code"] == "local_ai_unavailable"
        r = c.post("/api/ai/vision", headers=h, json={"image_data_url": _data_url("image/png", png_bytes(8, 8))})
        assert r.status_code == 503
        r = c.post("/api/media/generate", headers=h, json={"prompt": "西湖"})
        assert r.status_code == 400 and r.json()["detail"]["code"] == "model_not_configured"
        # knowledge search still works via the built-in hash vector fallback
        c.post("/api/knowledge", headers=h, json={"type": "restaurant", "title": "大马弄早餐", "content": "本地早餐葱包桧", "destination": "杭州", "tags": ["早餐"]})
        res = c.get("/api/knowledge?q=本地早餐", headers=h).json()
        assert res["retrieval"] == "local_hash_vector_cosine" and res["items"][0]["title"] == "大马弄早餐"
        # trips still generate via the deterministic engine without any model
        trip = create_trip(c, h)
        assert len(trip["plans"]) == 3 and trip["generation"]["ai_enhanced"] is False


def test_local_ai_configured_models_take_priority(local_app):
    client, headers, state = local_app
    ctx = client.app.state.ctx
    key_field = "api" + "_key"
    fake_chat_key = "test-priority-" + "chat-0001"
    fake_image_key = "test-priority-" + "image-0002"

    models = client.get("/api/models", headers=headers).json()["models"]
    qwen = next(m for m in models if m["provider"] == "local-ai" and m["model_id"] == "qwen3-1.7b")
    assert qwen["is_default"] is True  # no user-configured chat model yet

    r = client.post("/api/models", headers=headers, json={
        "name": "云端对话模型", "provider": "openai", "base_url": "https://api.openai.com/v1",
        key_field: fake_chat_key, "model_id": "chat-test", "model_type": "chat",
        "functions": ["assistant"], "priority": 100,
    })
    assert r.status_code == 200, r.text
    cloud = r.json()["model"]

    # Built-in local default is replaced by the configured chat model (priority 100 vs local 5),
    # and configured models are listed before built-in local models.
    models = client.get("/api/models", headers=headers).json()["models"]
    assert next(m for m in models if m["id"] == cloud["id"])["is_default"] is True
    assert next(m for m in models if m["id"] == qwen["id"])["is_default"] is False
    assert models[0]["id"] == cloud["id"]

    # Automatic resolution puts every configured model ahead of every built-in local model,
    # even for functions the configured model did not bind and despite local priority 5 < 100.
    for fn in ("assistant", "requirement_parsing", "summarization"):
        ordered = llm.resolve_models(ctx, fn)
        assert ordered[0]["id"] == cloud["id"], fn
        positions = {m["id"]: i for i, m in enumerate(ordered)}
        configured_max = max(positions[m["id"]] for m in ordered if m["provider"] != "local-ai")
        local_min = min(positions[m["id"]] for m in ordered if m["provider"] == "local-ai")
        assert configured_max < local_min, fn

    # Explicit function route to a local model still wins over automatic configured-first selection.
    routes = client.put("/api/models/routes", headers=headers, json={"routes": {"assistant": qwen["id"]}})
    assert routes.status_code == 200, routes.text
    assert llm.resolve_models(ctx, "assistant")[0]["id"] == qwen["id"]
    client.put("/api/models/routes", headers=headers, json={"routes": {"assistant": None}})

    # With an enabled configured chat model, built-in local cannot be chosen as the default chat model.
    blocked = client.post(f"/api/models/{qwen['id']}/default", headers=headers)
    assert blocked.status_code == 409 and blocked.json()["detail"]["code"] == "configured_model_preferred"

    # Configured image model also outranks built-in Tiny-SD when selecting an image model automatically.
    img = client.post("/api/models", headers=headers, json={
        "name": "云端图片模型", "provider": "custom", "base_url": "https://api.openai.com/v1",
        key_field: fake_image_key, "model_id": "image-test", "model_type": "image",
        "functions": ["image_generation"], "priority": 100,
    })
    assert img.status_code == 200, img.text
    img_ordered = llm.resolve_models(ctx, "image_generation")
    assert img_ordered[0]["provider"] != "local-ai" and any(m["provider"] == "local-ai" for m in img_ordered)

    # Disabling the configured chat model falls back to built-in Qwen3 as default after a sync.
    client.put(f"/api/models/{cloud['id']}", headers=headers, json={"enabled": False})
    models = client.get("/api/models", headers=headers).json()["models"]
    assert next(m for m in models if m["id"] == qwen["id"])["is_default"] is True


def test_local_ai_disabled_deployment_blocks_local_only_endpoints(tmp_path, fake_weather):
    """Cloud Web deployments set enable_local_ai=False: local-only endpoints must fail clearly
    without ever calling the loopback 11436 gateway (which may belong to another service)."""
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(503, json={"error": {"message": "Local runtime not found: python"}})

    application = create_app(
        data_dir=tmp_path / "cloud", seed=True, local_ai_transport=httpx.MockTransport(handler), enable_local_ai=False
    )
    with TestClient(application) as c:
        data = register(c, "cloudadmin", "Admin12345")
        h = {"Authorization": f"Bearer {data['token']}"}
        status = c.get("/api/local-ai/status", headers=h).json()
        assert status["available"] is False
        assert "当前部署未启用内置本地模型" in status["hint"]
        assert [m for m in c.get("/api/models", headers=h).json()["models"] if m["provider"] == "local-ai"] == []

        r = c.post("/api/ai/speech", headers=h, json={"text": "你好"})
        assert r.status_code == 503 and r.json()["detail"]["code"] == "local_ai_disabled"
        assert "无法合成语音导览" in r.json()["detail"]["message"]
        r2 = c.post("/api/ai/vision", headers=h, json={"image_data_url": _data_url("image/png", png_bytes(8, 8))})
        assert r2.status_code == 503 and r2.json()["detail"]["code"] == "local_ai_disabled"
        trip = create_trip(c, h)
        r3 = c.post(f"/api/trips/{trip['id']}/plans/{trip['plans'][0]['id']}/audio-guide", headers=h, json={"day": 1})
        assert r3.status_code == 503 and r3.json()["detail"]["code"] == "local_ai_disabled"
        assert calls == []  # never touched 127.0.0.1:11436
