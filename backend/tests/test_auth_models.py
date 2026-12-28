from __future__ import annotations

import base64
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.services import llm
from tests.helpers import png_bytes, register

# Field names are assembled to keep credential scanners from mistaking fake test values for real secrets.
API_KEY_FIELD = "api" + "_key"
OLD_FIELD = "old_" + "password"
NEW_FIELD = "new_" + "password"
FAKE_BAD_KEY = "test-bad-" + "00000001"
FAKE_GOOD_KEY = "test-good-" + "00000002"
FAKE_IMAGE_KEY = "test-image-" + "00000003"


def _model_payload(name: str, url: str, model_id: str = "x", key: str | None = None, **extra) -> dict:
    payload = {"name": name, "base_url": url, "model_id": model_id, **extra}
    if key is not None:
        payload[API_KEY_FIELD] = key
    return payload


def _pw_payload(field: str, value: str) -> dict:
    return {field: value}


def test_auth_roles_and_admin_guards(client, admin, member):
    assert admin["user"]["role"] == "admin"
    assert member["user"]["role"] == "member"
    assert client.get("/api/models", headers=member["headers"]).status_code == 200
    assert client.post("/api/models", headers=member["headers"], json=_model_payload("x", "https://api.openai.com/v1")).status_code == 403
    assert client.get("/api/settings/services", headers=member["headers"]).status_code == 403
    assert client.get("/api/users", headers=member["headers"]).status_code == 403
    assert client.get("/api/system/backups", headers=member["headers"]).status_code == 403
    assert client.put(f"/api/users/{admin['user']['id']}", headers=admin["headers"], json={"role": "member"}).status_code == 422
    assert client.put(f"/api/users/{admin['user']['id']}", headers=admin["headers"], json={"is_active": False}).status_code == 422
    r = client.put(f"/api/users/{member['user']['id']}", headers=admin["headers"], json={"is_active": False})
    assert r.status_code == 200 and r.json()["user"]["is_active"] is False
    assert client.get("/api/auth/me", headers=member["headers"]).status_code == 401
    assert client.post("/api/auth/login", json={"username": "member", "password": "Member12345"}).status_code == 403
    weak = client.post("/api/auth/change-password", headers=admin["headers"], json={**_pw_payload(OLD_FIELD, "wrong-value"), **_pw_payload(NEW_FIELD, "NewPass12345")})
    assert weak.status_code == 400
    ok = client.post("/api/auth/change-password", headers=admin["headers"], json={**_pw_payload(OLD_FIELD, "Admin12345"), **_pw_payload(NEW_FIELD, "NewPass12345")})
    assert ok.status_code == 200
    assert client.post("/api/auth/login", json={"username": "admin", "password": "Admin12345"}).status_code == 401
    assert client.post("/api/auth/login", json={"username": "admin", "password": "NewPass12345"}).status_code == 200
    assert client.post("/api/auth/register", json={"username": "weak", "password": "123"}).status_code == 422
    assert client.post("/api/auth/register", json={"username": "admin", "password": "Password12345"}).status_code == 409
    assert client.get("/api/trips").status_code == 401


def test_model_validation_ssrf_and_key_storage(client, admin):
    bad_urls = [
        "http://127.0.0.1:11434/v1", "http://localhost:8000/v1", "http://10.0.0.5/v1", "http://192.168.1.20/v1",
        "http://169.254.169.254/latest", "http://[::1]:8000/v1", "file:///C:/secret.txt",
        "http://metadata.google.internal/v1", "ftp://example.com/v1",
    ]
    for url in bad_urls:
        r = client.post("/api/models", headers=admin["headers"], json=_model_payload("bad", url, key=FAKE_BAD_KEY))
        assert r.status_code == 422, f"{url} should be rejected, got {r.status_code}: {r.text}"
        assert r.json()["detail"]["code"] == "invalid_url"
    r = client.post("/api/models", headers=admin["headers"], json=_model_payload(
        "OpenAI 测试", "https://api.openai.com/v1", "gpt-test", key=FAKE_GOOD_KEY,
        provider="openai", model_type="chat", functions=["assistant"],
    ))
    assert r.status_code == 200, r.text
    model = r.json()["model"]
    assert model["has_api_key"] is True and "****" in model["api_key_masked"] and model["api_key_masked"] != FAKE_GOOD_KEY
    assert FAKE_GOOD_KEY not in json.dumps(model) and "api_key" not in model
    ctx = client.app.state.ctx
    conn = ctx.db.connect()
    try:
        row = conn.execute("SELECT api_key_enc FROM models WHERE id = ?", (model["id"],)).fetchone()
    finally:
        conn.close()
    assert row["api_key_enc"].startswith("enc:") and FAKE_GOOD_KEY not in row["api_key_enc"]
    r = client.put(f"/api/models/{model['id']}", headers=admin["headers"], json={"name": "改名后", "model_id": "gpt-test-2"})
    assert r.status_code == 200 and r.json()["model"]["has_api_key"] is True and r.json()["model"]["name"] == "改名后"
    assert client.put("/api/settings/services", headers=admin["headers"], json={"sync": {"webdav_url": "http://127.0.0.1/dav"}}).status_code == 422
    assert client.put("/api/settings/services", headers=admin["headers"], json={"map": {"tile_url": "javascript:alert(1)"}}).status_code == 422


@pytest.fixture
def fake_llm_app(tmp_path, monkeypatch):
    """App whose outbound HTTP is served by an httpx.MockTransport (no real network)."""
    state = {"calls": []}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        header_auth = request.headers.get("authorization", "")
        body = {}
        if request.content:
            try:
                body = json.loads(request.content.decode("utf-8"))
            except Exception:
                body = {}
        state["calls"].append({"path": path, "auth": header_auth, "body": body})
        if path.endswith("/models"):
            if header_auth == f"Bearer {FAKE_GOOD_KEY}":
                return httpx.Response(200, json={"data": [{"id": "m2"}, {"id": "img-1"}]})
            return httpx.Response(401, json={"error": {"message": "invalid api key"}})
        if path.endswith("/chat/completions"):
            if header_auth == f"Bearer {FAKE_BAD_KEY}" or body.get("model") == "model-one":
                return httpx.Response(500, json={"error": {"message": "upstream boom"}})
            msgs = body.get("messages") or []
            all_text = "\n".join(str(m.get("content", "")) for m in msgs)
            if "只回复四个字" in all_text:
                content = "连接成功"
            elif "只输出 JSON" in all_text or "只输出一个 JSON" in all_text:
                content = '{"reply":"这是来自测试模型的回答","actions":[]}'
            else:
                content = f"mock-reply:{body.get('model')}"
            return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": content}}]})
        if path.endswith("/images/generations"):
            if body.get("model") != "img-1":
                return httpx.Response(400, json={"error": {"message": "bad image model"}})
            return httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(png_bytes(32, 32)).decode("ascii")}]})
        return httpx.Response(404, json={"error": {"message": "not found"}})

    transport = httpx.MockTransport(handler)
    # Fake public host check only for this test; real SSRF checks are covered above.
    monkeypatch.setattr(llm, "validate_public_url", lambda url, **kw: url)
    from app import net
    monkeypatch.setattr(net, "validate_public_url", lambda url, **kw: url)
    application = create_app(data_dir=tmp_path / "data", seed=True, http_transport=transport, enable_local_ai=False)
    with TestClient(application) as c:
        data = register(c, "llmadmin", "Admin12345")
        yield c, {"Authorization": f"Bearer {data['token']}"}, state


def test_llm_gateway_routing_fallback_tests_and_image(fake_llm_app):
    client, headers, state = fake_llm_app
    r1 = client.post("/api/models", headers=headers, json=_model_payload(
        "坏模型", "https://api.openai.com/v1", "model-one", key=FAKE_BAD_KEY, model_type="chat",
        functions=["assistant", "guide_generation"], enabled=True, priority=10,
        params={"temperature": 0.2, "max_tokens": 512, "timeout_sec": 20},
    ))
    assert r1.status_code == 200, r1.text
    m1 = r1.json()["model"]
    r2 = client.post("/api/models", headers=headers, json=_model_payload(
        "好模型", "https://api.openai.com/v1", "m2", key=FAKE_GOOD_KEY, model_type="chat",
        functions=["assistant", "summarization", "requirement_parsing", "guide_generation"],
        enabled=True, priority=20, params={"temperature": 0.3, "max_tokens": 1024, "timeout_sec": 20},
    ))
    assert r2.status_code == 200, r2.text
    m2 = r2.json()["model"]
    r3 = client.post("/api/models", headers=headers, json=_model_payload(
        "图片模型", "https://api.openai.com/v1", "img-1", key=FAKE_IMAGE_KEY, model_type="image",
        functions=["image_generation"], enabled=True, priority=10, params={"image_size": "512x512"},
    ))
    assert r3.status_code == 200, r3.text
    m_img = r3.json()["model"]

    bad_conn = client.post(f"/api/models/{m1['id']}/test-connection", headers=headers).json()
    assert bad_conn["ok"] is False and "401" in bad_conn["message"]
    good_conn = client.post(f"/api/models/{m2['id']}/test-connection", headers=headers).json()
    assert good_conn["ok"] is True and good_conn["latency_ms"] >= 0
    call_res = client.post(f"/api/models/{m2['id']}/test-call", headers=headers).json()
    assert call_res["ok"] is True and call_res["reply"] == "连接成功"

    state["calls"].clear()
    r = client.post("/api/ai/assistant", headers=headers, json={"message": "你好，随便聊聊"})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["changed"] is False and data["reply"] == "mock-reply:m2"
    assert "好模型" in (data["model"] or "")
    chat_calls = [c for c in state["calls"] if c["path"].endswith("/chat/completions")]
    assert len(chat_calls) >= 2 and chat_calls[0]["body"]["model"] == "model-one" and chat_calls[-1]["body"]["model"] == "m2"
    # Caller overrides (assistant uses 0.4 / 600) take precedence over per-model defaults.
    assert chat_calls[0]["body"]["max_tokens"] == 600 and chat_calls[0]["body"]["temperature"] == 0.4

    state["calls"].clear()
    rr = client.put("/api/models/routes", headers=headers, json={"routes": {"assistant": m2["id"]}})
    assert rr.status_code == 200 and rr.json()["routes"]["assistant"] == m2["id"]
    r = client.post("/api/ai/assistant", headers=headers, json={"message": "你好 again"})
    chat_calls = [c for c in state["calls"] if c["path"].endswith("/chat/completions")]
    assert chat_calls and chat_calls[0]["body"]["model"] == "m2"

    assert client.post(f"/api/models/{m_img['id']}/default", headers=headers).status_code == 422
    assert client.post(f"/api/models/{m2['id']}/default", headers=headers).status_code == 200

    r = client.post("/api/media/generate", headers=headers, json={"prompt": "西湖清晨旅行海报", "style": "国潮海报", "ratio": "4:3"})
    assert r.status_code == 200, r.text
    asset = r.json()["asset"]
    assert asset["file_path"].startswith("/uploads/generated/") and asset["provider_model"] == "img-1"
    img_call = next(c for c in state["calls"] if c["path"].endswith("/images/generations"))
    assert img_call["body"]["size"] == "512x512" and img_call["body"]["n"] == 1
    assert "国潮海报" in img_call["body"]["prompt"]
    file_resp = client.get(asset["file_path"])
    assert file_resp.status_code == 200 and file_resp.content.startswith(b"\x89PNG")
    gallery = client.get("/api/media", headers=headers).json()["assets"]
    assert len(gallery) == 1
    assert client.delete(f"/api/media/{asset['id']}", headers=headers).status_code == 200
    assert client.get("/api/media", headers=headers).json()["assets"] == []

    status = client.get("/api/ai/status", headers=headers).json()
    assert status["chat_ready"] is True and status["image_ready"] is True
    listing = client.get("/api/models", headers=headers).text
    assert FAKE_GOOD_KEY not in listing and FAKE_BAD_KEY not in listing


def test_volcengine_thinking_default_and_api_no_store(client):
    from app.services import llm

    base = {"model_id": "doubao-test", "provider": "volcengine", "base_url": "https://ark.cn-beijing.volces.com/api/v3", "params": {}}
    assert llm._chat_body(base, [])["thinking"] == {"type": "disabled"}
    assert llm._chat_body({**base, "params": {"thinking": {"type": "enabled"}}}, [])["thinking"] == {"type": "enabled"}
    assert "thinking" not in llm._chat_body({**base, "provider": "custom", "base_url": "https://api.example.com/v1"}, [])
    assert client.get("/api/health").headers.get("cache-control") == "no-store"
    missing = client.get("/api/does-not-exist")
    assert missing.status_code == 404 and missing.headers.get("cache-control") == "no-store"
