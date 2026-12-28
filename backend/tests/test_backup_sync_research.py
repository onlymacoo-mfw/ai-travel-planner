from __future__ import annotations

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app import net
from app.main import create_app
from app.services import backup_service, destination_service, llm, search_service, sync_service, weather_service
from tests.helpers import auth, create_trip, png_bytes, register

AUTH_FIELD = "auth_" + "value"
DAV_USER = "dav-user"
DAV_SECRET = "dav-app-" + "00000001"
SYNC_PHRASE = "Sync" + "Pass123"
REAL_VALIDATE = net.validate_public_url  # captured before per-test monkeypatching


def test_backup_encrypt_restore_roundtrip(client, admin, fake_weather):
    h = admin["headers"]
    trip = create_trip(client, h)
    client.post("/api/knowledge", headers=h, json={"type": "note", "title": "备份前的记录", "content": "这条记录应该出现在备份里"})
    up = client.post("/api/knowledge/upload-photo", headers=h, files={"file": ("p.png", png_bytes(16, 16), "image/png")})
    assert up.status_code == 200
    created = client.post("/api/system/backups", headers=h, json={"passphrase": SYNC_PHRASE})
    assert created.status_code == 200, created.text
    filename = created.json()["filename"]
    assert filename.endswith(".atpbak")
    listing = client.get("/api/system/backups", headers=h).json()["backups"]
    assert any(b["filename"] == filename for b in listing)
    dl = client.get(f"/api/system/backups/{filename}/download", headers=h)
    assert dl.status_code == 200 and len(dl.content) > 1000
    blob = dl.content
    # Encrypted blob must not expose plaintext content.
    assert "备份前的记录".encode("utf-8") not in blob
    assert b"SQLite format 3" not in blob
    # wrong passphrase rejected
    bad = client.post("/api/system/backups/restore", headers=h, files={"file": ("b.atpbak", blob, "application/octet-stream")}, data={"passphrase": "WrongPass999"})
    assert bad.status_code == 400 and bad.json()["detail"]["code"] == "invalid_passphrase"
    # tampered blob rejected
    tampered = blob[:-5] + b"AAAAA"
    bad2 = client.post("/api/system/backups/restore", headers=h, files={"file": ("b.atpbak", tampered, "application/octet-stream")}, data={"passphrase": SYNC_PHRASE})
    assert bad2.status_code == 400
    # mutate state after backup
    client.post("/api/knowledge", headers=h, json={"type": "note", "title": "备份后的记录", "content": "恢复后应该消失"})
    client.delete(f"/api/trips/{trip['id']}", headers=h)
    assert len(client.get("/api/knowledge", headers=h).json()["items"]) == 2
    # restore
    restored = client.post("/api/system/backups/restore", headers=h, files={"file": ("b.atpbak", blob, "application/octet-stream")}, data={"passphrase": SYNC_PHRASE})
    assert restored.status_code == 200, restored.text
    body = restored.json()
    assert body["restored"] is True and body["safety_backup"]
    items = client.get("/api/knowledge", headers=h).json()["items"]
    titles = [i["title"] for i in items]
    assert "备份前的记录" in titles and "备份后的记录" not in titles
    assert client.get(f"/api/trips/{trip['id']}", headers=h).status_code == 200
    # uploaded file survived backup/restore
    photo = client.get(up.json()["image_path"])
    assert photo.status_code == 200 and photo.content.startswith(b"\x89PNG")
    # weak passphrase rejected; invalid filenames rejected
    assert client.post("/api/system/backups", headers=h, json={"passphrase": "123"}).status_code == 422
    assert client.get("/api/system/backups/..%2Fsecret.txt/download", headers=h).status_code in (404, 422)
    # delete backup
    assert client.delete(f"/api/system/backups/{filename}", headers=h).status_code == 200
    assert all(b["filename"] != filename for b in client.get("/api/system/backups", headers=h).json()["backups"])


def test_webdav_sync_with_fake_transport(tmp_path, monkeypatch):
    store: dict[str, bytes] = {}
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        calls.append(f"{request.method} {url}")
        if request.method in ("PROPFIND", "OPTIONS"):
            if "Authorization" not in request.headers:
                return httpx.Response(401)
            return httpx.Response(207, content=b"<?xml version='1.0'?><multistatus xmlns='DAV:'></multistatus>")
        if request.method == "MKCOL":
            return httpx.Response(201)
        if request.method == "PUT":
            store[url] = request.content
            return httpx.Response(201)
        if request.method == "GET":
            if url in store:
                return httpx.Response(200, content=store[url], headers={"Content-Type": "application/octet-stream"})
            return httpx.Response(404)
        return httpx.Response(405)

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(net, "validate_public_url", lambda url, **kw: url)
    monkeypatch.setattr(sync_service, "validate_public_url", lambda url, **kw: url)
    from app.routers import system as system_router
    monkeypatch.setattr(system_router, "validate_public_url", lambda url, **kw: url)
    application = create_app(data_dir=tmp_path / "syncdata", seed=True, http_transport=transport, enable_local_ai=False)
    with TestClient(application) as c:
        data = register(c, "syncadmin", "Admin12345")
        h = {"Authorization": f"Bearer {data['token']}"}
        config = {"sync": {
            "enabled": True, "webdav_url": "https://dav.example.com/dav/", "username": DAV_USER,
            AUTH_FIELD: DAV_SECRET, "remote_path": "/aitravelplanner/backup.atpsync",
        }}
        r = c.put("/api/settings/services", headers=h, json=config)
        assert r.status_code == 200, r.text
        assert r.json()["sync"]["has_auth_value"] is True
        assert DAV_SECRET not in r.text  # secret never returned
        # test connection
        t = c.post("/api/sync/test", headers=h).json()
        assert t["ok"] is True
        # create data, upload snapshot with explicit passphrase
        c.post("/api/knowledge", headers=h, json={"type": "note", "title": "云端同步前", "content": "第一版"})
        up = c.post("/api/sync/upload", headers=h, json={"passphrase": SYNC_PHRASE})
        assert up.status_code == 200, up.text
        assert up.json()["ok"] is True and len(store) == 1
        stored_url, stored_blob = next(iter(store.items()))
        assert stored_url == "https://dav.example.com/dav/aitravelplanner/backup.atpsync"
        assert "云端同步前".encode("utf-8") not in stored_blob
        assert any(call.startswith("MKCOL") for call in calls)
        # mutate and download/restore
        c.post("/api/knowledge", headers=h, json={"type": "note", "title": "本地新增", "content": "应被云端版本覆盖"})
        assert len(c.get("/api/knowledge", headers=h).json()["items"]) == 2
        down = c.post("/api/sync/download", headers=h, json={"passphrase": SYNC_PHRASE})
        assert down.status_code == 200, down.text
        assert down.json()["restored"] is True
        titles = [i["title"] for i in c.get("/api/knowledge", headers=h).json()["items"]]
        assert titles == ["云端同步前"]
        # wrong passphrase can't decrypt cloud blob
        bad = c.post("/api/sync/download", headers=h, json={"passphrase": "WrongPhrase999"})
        assert bad.status_code == 400
        # 404 when remote file missing
        store.clear()
        missing = c.post("/api/sync/download", headers=h, json={"passphrase": SYNC_PHRASE})
        assert missing.status_code == 404 and "云端尚无备份" in missing.json()["detail"]["message"]
        # private WebDAV URL rejected at settings layer (restore the real validator for this check)
        monkeypatch.setattr(system_router, "validate_public_url", REAL_VALIDATE)
        assert c.put("/api/settings/services", headers=h, json={"sync": {"webdav_url": "http://192.168.1.3/dav"}}).status_code == 422


def test_source_classification_and_so360_parse():
    assert search_service.classify_source("https://www.hangzhou.gov.cn/col/1.html")["source_tier"] == 1
    assert search_service.classify_source("https://www.amap.com/ssr/city-map/hangzhou")["source_tier"] == 2
    assert search_service.classify_source("https://baike.baidu.com/item/x")["source_tier"] == 3
    assert search_service.classify_source("https://www.xiaohongshu.com/explore/1")["source_tier"] == 4
    assert search_service.classify_source("https://zhuanlan.zhihu.com/p/1")["source_tier"] == 3
    assert search_service.classify_source("https://m.hz.bendibao.com/tour/1.shtm")["source_tier"] == 2
    sample = (
        '<li class="res-list x"><h3 class="res-title"><a href="https://www.so.com/link?m=aaa" data-mdurl="https://www.so.com/link?m=aaa">'
        '<em>杭州</em>灵隐寺 开放时间</a></h3><p class="res-desc"><span data-result-summary>灵隐寺开放时间 7:00-18:00，需预约。</span></p>'
        '<p class="g-linkinfo"><cite>www.hangzhou.gov.cn</cite></p></li>'
        '<li class="res-list"><h3 class="res-title"><a href="https://baijiahao.baidu.com/s?id=1">自媒体攻略</a></h3>'
        '<p class="res-desc">本地人推荐</p></li>'
    )
    items = search_service._parse_so360_html(sample)
    assert len(items) == 2
    assert items[0]["href"].startswith("https://www.so.com/link") and items[0]["domain_hint"] == "www.hangzhou.gov.cn"
    assert "开放时间" in items[0]["snippet"] and items[1]["direct"] == "https://baijiahao.baidu.com/s?id=1"


def test_baidu_html_parser():
    page = (
        '<h3 class="t"><a href="http://www.baidu.com/link?url=abc">杭州灵隐寺开放时间与预约 - 官方</a></h3>'
        '<div class="c-abstract">灵隐寺开放时间 07:00-18:00，需提前预约，具体以官方公告为准。</div>'
        '<h3 class="t"><a href="http://www.baidu.com/link?url=def">扫码下载百度App</a></h3>'
        '<h3><a href="https://www.baidu.com/link?url=ghi">杭州本地老字号美食推荐</a></h3>'
        '<p class="c-abstract">本地人常去的老字号与小吃街，避开纯网红店。</p>'
    )
    items = search_service._parse_baidu_html(page, 5)
    assert len(items) == 2  # 百度App promo heading is skipped
    assert items[0]["title"].startswith("杭州灵隐寺") and "07:00-18:00" in items[0]["snippet"]
    assert items[1]["href"].endswith("ghi") and "老字号" in items[1]["snippet"]


def test_so360_async_resolves_redirect(tmp_path, monkeypatch):
    page = (
        '<li class="res-list"><h3 class="res-title"><a href="https://www.so.com/link?m=one" data-mdurl="https://www.so.com/link?m=one">'
        '杭州灵隐寺预约指南</a></h3><p class="res-desc">飞来峰景区预约入口与开放时间说明</p><p class="g-linkinfo"><cite>www.hangzhou.gov.cn</cite></p></li>'
        '<li class="res-list"><h3 class="res-title"><a href="https://baijiahao.baidu.com/s?id=2">自媒体推荐</a></h3>'
        '<p class="res-desc">网红打卡</p></li>'
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/s":
            return httpx.Response(200, text=page)
        if request.url.path == "/link":
            return httpx.Response(200, text='<script>window.location.replace("https://www.hangzhou.gov.cn/col/abc.html")</script>')
        return httpx.Response(404)

    monkeypatch.setattr(net, "validate_public_url", lambda url, **kw: url)
    application = create_app(data_dir=tmp_path / "s360", seed=False, http_transport=httpx.MockTransport(handler), enable_local_ai=False)
    with TestClient(application):
        ctx = application.state.ctx
        import asyncio
        res = asyncio.run(search_service._so360(ctx, "杭州 灵隐寺 预约", 5))
        assert len(res) == 2
        assert res[0]["url"] == "https://www.hangzhou.gov.cn/col/abc.html" and res[0]["source_tier"] == 1
        assert res[1]["url"].startswith("https://baijiahao.baidu.com") and res[1]["source_tier"] == 4


class _FakeSearch:
    def __init__(self):
        self.queries = []

    async def __call__(self, ctx, query, max_results=8):
        self.queries.append(query)
        n = len(self.queries)
        return {
            "query": query, "provider": "so360", "fetched_at": "2026-12-27T00:00:00Z", "fallback": False, "warnings": [],
            "results": [
                {"title": f"官方资料{n}", "url": f"https://www.hangzhou.gov.cn/art/{n}.html", "snippet": f"官方来源摘要 {n}：灵隐寺开放时间以官方公告为准。",
                 "published": "", "provider": "so360", "domain": "www.hangzhou.gov.cn", "source_tier": 1, "tier_label": "第一优先级 · 官方来源", "source_category": "政府/官方机构", "credibility_score": 5},
                {"title": f"社区攻略{n}", "url": f"https://www.zhihu.com/question/{n}", "snippet": f"游客经验 {n}：建议早上前往。", "published": "", "provider": "so360",
                 "domain": "www.zhihu.com", "source_tier": 3, "tier_label": "第三优先级 · 社区与百科", "source_category": "百科/社区/论坛", "credibility_score": 3},
            ],
        }


def test_research_destination_with_llm_extraction(client, admin, monkeypatch):
    fake_search = _FakeSearch()
    monkeypatch.setattr(destination_service, "web_search_with_fallback", fake_search)
    llm_output = {
        "summary": "杭州历史文化悠久，西湖与灵隐寺是核心体验；开放时间与预约请以官方公告为准。",
        "sections": [{"key": "overview", "summary": "官方资料显示杭州为历史文化名城 [来源1]。"}, {"key": "practical", "summary": "建议错峰出行 [来源2]。"}],
        "pois": [
            {"name": "测试抽取景点", "category": "历史人文", "address": "杭州市测试路1号", "highlights": "官方来源提到的代表性景点", "issues": "节假日人多",
             "open_hours": "未核实", "ticket_price": "未核实", "ticket_cost": 30, "recommended_minutes": 90, "booking_required": True,
             "booking_note": "以官方公告为准", "tags": ["历史", "室内"], "source_index": 1, "lat": 30.25, "lon": 120.15},
            {"name": "无来源景点", "category": "景点", "source_index": 99},
        ],
        "foods": [{"name": "测试本地小吃", "kind": "本地小吃", "area": "老城", "description": "摘要提到的本地小吃", "price_range": "未核实", "avg_cost": 30, "source_index": 2}],
        "tips": ["使用官方渠道预约"],
    }

    def fake_resolve(ctx, fn):
        return [{"id": 1, "name": "测试模型"}] if fn in ("summarization", "guide_generation", "requirement_parsing") else []

    async def fake_chat(ctx, function_name, messages, **kw):
        return {"content": json.dumps(llm_output, ensure_ascii=False), "model_id": 1, "model_name": "测试模型", "upstream_model": "test-llm", "attempts": [], "elapsed_ms": 5}

    monkeypatch.setattr(llm, "resolve_models", fake_resolve)
    monkeypatch.setattr(llm, "chat_with_fallback", fake_chat)

    dests = client.get("/api/destinations", headers=admin["headers"]).json()["destinations"]
    hz = next(d for d in dests if d["name"] == "杭州")
    r = client.post(f"/api/destinations/{hz['id']}/research", headers=admin["headers"], json={"use_llm": True})
    assert r.status_code == 200, r.text
    report = r.json()["report"]
    assert len(fake_search.queries) == 6
    assert report["engine"].startswith("search+llm:")
    assert report["summary"].startswith("杭州历史文化悠久")
    assert report["tier_counts"]["1"] == 6 and report["tier_counts"]["3"] == 6
    assert report["new_pois"] == 0  # seeded destination is not mutated by LLM extraction
    bundle = r.json()["bundle"]
    assert bundle["latest_research"]["tier_counts"]["1"] == 6
    assert any("官方资料" in s["title"] for s in bundle["latest_research"]["sources"])
    assert len(bundle["pois"]) == 13  # seed preserved
    overview = next(s for s in report["sections"] if s["key"] == "overview")
    assert "历史文化名城" in overview["summary"]

    # Dynamic destination: LLM extraction inserts cited POIs only, marked low credibility/unverified.
    from app.db import now_iso
    ctx = client.app.state.ctx
    conn = ctx.db.connect()
    try:
        cur = conn.execute(
            "INSERT INTO destinations (name, province, country, description, lat, lon, is_seed, source_name, source_url, credibility, created_at, updated_at) VALUES (?,?,?,?,?,?,0,?,?,?,?,?)",
            ("测试城", "测试省", "中国", "动态测试目的地", 30.30, 120.20, "公开资料", "https://example.gov.cn/", "待核实", now_iso(), now_iso()),
        )
        dest_id = int(cur.lastrowid)
        conn.commit()
    finally:
        conn.close()
    r2 = client.post(f"/api/destinations/{dest_id}/research", headers=admin["headers"], json={"use_llm": True})
    assert r2.status_code == 200, r2.text
    assert r2.json()["report"]["new_pois"] == 1
    bundle2 = r2.json()["bundle"]
    names = [p["name"] for p in bundle2["pois"]]
    assert names == ["测试抽取景点"]  # the uncited POI (source_index 99) is rejected
    poi = bundle2["pois"][0]
    assert poi["source_tier"] == 1 and "hangzhou.gov.cn" in poi["source_url"]
    assert "未核实" in poi["credibility"]
    assert [f["name"] for f in bundle2["foods"]] == ["测试本地小吃"]
    # second research keeps the destination but does not duplicate extracted POIs
    r3 = client.post(f"/api/destinations/{dest_id}/research", headers=admin["headers"], json={"use_llm": True})
    assert r3.status_code == 200 and len(r3.json()["bundle"]["pois"]) == 1


def test_research_without_llm_and_failure(client, admin, monkeypatch):
    fake_search = _FakeSearch()
    monkeypatch.setattr(destination_service, "web_search_with_fallback", fake_search)
    monkeypatch.setattr(llm, "resolve_models", lambda ctx, fn: [])
    dests = client.get("/api/destinations", headers=admin["headers"]).json()["destinations"]
    hz = next(d for d in dests if d["name"] == "杭州")
    r = client.post(f"/api/destinations/{hz['id']}/research", headers=admin["headers"], json={"use_llm": True})
    assert r.status_code == 200
    rep = r.json()["report"]
    assert rep["engine"] == "search_only" and rep["summary"].startswith("本次联网检索共获取")
    assert any("未配置可用的大模型" in w for w in rep["warnings"])
    assert rep["sources"] and rep["sections"]

    async def fail_search(ctx, query, max_results=8):
        raise search_service.SearchError("模拟搜索失败")

    monkeypatch.setattr(destination_service, "web_search_with_fallback", fail_search)
    r_fail = client.post(f"/api/destinations/{hz['id']}/research", headers=admin["headers"], json={"use_llm": False})
    assert r_fail.status_code == 502 and r_fail.json()["detail"]["code"] == "search_failed"


def test_quick_research_creates_dynamic_destination(client, admin, monkeypatch):
    async def fake_geocode(ctx, name):
        return {"name": name, "lat": 36.0671, "lon": 120.3826, "country": "中国", "admin1": "山东省", "timezone": "Asia/Shanghai"}

    fake_search = _FakeSearch()

    async def fake_chat(ctx, function_name, messages, **kw):
        data = {
            "summary": "青岛概况摘要（基于检索来源）。",
            "sections": [{"key": "overview", "summary": "青岛是海滨城市 [来源1]。"}],
            "pois": [
                {"name": "栈桥", "category": "城市地标", "address": "青岛市市南区", "highlights": "海滨地标", "issues": "节假日人多", "open_hours": "未核实",
                 "ticket_price": "免费", "ticket_cost": 0, "recommended_minutes": 60, "booking_required": False, "booking_note": "未核实",
                 "tags": ["海滨", "地标"], "source_index": 1, "lat": 36.06, "lon": 120.32},
                {"name": "八大关", "category": "历史街区", "address": "青岛市市南区", "highlights": "近代建筑", "issues": "部分区域人多", "open_hours": "未核实",
                 "ticket_price": "免费", "ticket_cost": 0, "recommended_minutes": 120, "booking_required": False, "booking_note": "未核实",
                 "tags": ["建筑", "街区"], "source_index": 1, "lat": 36.05, "lon": 120.35},
            ],
            "foods": [{"name": "青岛啤酒街", "kind": "美食街", "area": "市北区", "description": "海鲜与啤酒", "price_range": "约80元/人", "avg_cost": 80, "source_index": 2}],
            "tips": ["海边风大注意保暖"],
        }
        return {"content": json.dumps(data, ensure_ascii=False), "model_id": 1, "model_name": "测试模型", "upstream_model": "test", "attempts": [], "elapsed_ms": 5}

    monkeypatch.setattr(weather_service, "geocode_city", fake_geocode)
    monkeypatch.setattr(destination_service, "web_search_with_fallback", fake_search)
    monkeypatch.setattr(llm, "resolve_models", lambda ctx, fn: [{"id": 1, "name": "测试模型"}])
    monkeypatch.setattr(llm, "chat_with_fallback", fake_chat)
    r = client.post("/api/destinations/quick-research", headers=admin["headers"], json={"city": "青岛"})
    assert r.status_code == 200, r.text
    bundle = r.json()["bundle"]
    assert bundle["destination"]["name"] == "青岛" and not bundle["destination"]["is_seed"]
    assert bundle["destination"]["lat"] == 36.0671
    assert len(bundle["pois"]) == 2 and bundle["pois"][0]["name"] == "栈桥"
    assert bundle["latest_research"]["engine"].startswith("search+llm:")
    # unknown city can't be geocoded
    async def no_geo(ctx, name):
        return None
    monkeypatch.setattr(weather_service, "geocode_city", no_geo)
    r2 = client.post("/api/destinations/quick-research", headers=admin["headers"], json={"city": "不存在的城市"})
    assert r2.status_code == 404
