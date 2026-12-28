"""Browser-driven verification for built-in local AI features (real local gateway on 127.0.0.1:11436)."""
from __future__ import annotations

import os
import re
import sys
import traceback
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = os.environ.get("ATP_UI_BASE", "http://127.0.0.1:8766")
ROOT = Path(__file__).resolve().parent.parent
OUT = Path(os.environ.get("ATP_UI_OUT", ROOT / "data" / "ui-local-ai"))
OUT.mkdir(parents=True, exist_ok=True)
ICON = ROOT / "desktop" / "build" / "icon-256.png"

CHROME_CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]


def find_browser() -> str | None:
    for c in CHROME_CANDIDATES:
        if Path(c).is_file():
            return c
    return None


def main() -> int:
    exe = find_browser()
    steps: list[dict] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, executable_path=exe, args=["--no-sandbox", "--disable-dev-shm-usage"])
        ctx = browser.new_context(viewport={"width": 1440, "height": 920}, locale="zh-CN", accept_downloads=True)
        page = ctx.new_page()
        page.set_default_timeout(20000)
        console_errors: list[str] = []
        page_errors: list[str] = []

        def on_console(msg):
            if msg.type != "error":
                return
            text = msg.text
            if "tile.openstreetmap" in text or ("net::" in text and "ERR_" in text):
                return
            console_errors.append(text[:400])

        page.on("console", on_console)
        page.on("pageerror", lambda err: page_errors.append(str(err)[:600]))

        def shot(name: str):
            try:
                page.screenshot(path=str(OUT / name), full_page=False)
            except Exception as e:  # pragma: no cover
                print("screenshot failed", name, e)

        def step(name: str):
            steps.append({"step": name, "console_errors": list(console_errors), "page_errors": list(page_errors), "url": page.url})
            print(f"[STEP] {name} | url={page.url} | console={len(console_errors)} pageerr={len(page_errors)}")
            if console_errors:
                print("   console:", console_errors[-2:])
            if page_errors:
                print("   pageerror:", page_errors[-2:])
            console_errors.clear()
            page_errors.clear()

        def wait_img(selector: str, timeout: int = 20000):
            page.wait_for_function(
                """(sel) => { const img = document.querySelector(sel); return img && img.complete && img.naturalWidth > 0; }""",
                arg=selector,
                timeout=timeout,
            )

        try:
            # ---------- login / register first admin ----------
            page.goto(BASE + "/login", wait_until="domcontentloaded")
            page.wait_for_selector(".login-card", timeout=15000)
            page.wait_for_timeout(400)
            if page.locator("input[autocomplete='nickname']").count() > 0:
                page.fill("input[autocomplete='nickname']", "小林")
                page.fill("input[autocomplete='username']", "lin")
                page.fill("input[autocomplete='new-password']", "Travel12345")
                page.locator("input[autocomplete='new-password']").nth(1).fill("Travel12345")
            else:
                page.fill("input[autocomplete='username']", os.environ.get("ATP_UI_USER", "lin"))
                page.fill("input[autocomplete='current-password']", os.environ.get("ATP_UI_PASS", "Travel12345"))
            page.click("button[type='submit']")
            page.wait_for_url(BASE + "/", timeout=15000)
            page.wait_for_timeout(1000)
            step("login")

            # ---------- 1. Models: local AI panel + built-in models ----------
            page.goto(BASE + "/models", wait_until="domcontentloaded")
            page.wait_for_selector(".local-ai-panel", timeout=15000)
            page.wait_for_function(
                """() => { const p = document.querySelector('.local-ai-panel'); return p && p.innerText.includes('网关在线'); }""",
                timeout=20000,
            )
            page.wait_for_function("() => document.querySelectorAll('.model-card-local').length >= 3", timeout=15000)
            local_cards = page.locator(".model-card-local")
            print("local model cards:", local_cards.count())
            for i in range(local_cards.count()):
                print("  card:", local_cards.nth(i).locator(".model-name").inner_text().replace("\n", " ")[:90])
            caps = page.locator(".local-cap-item")
            print("capability items:", caps.count(), "|", [caps.nth(i).inner_text().split("\n")[0] for i in range(caps.count())])
            assert local_cards.count() == 3, "expected 3 built-in local model cards"
            assert page.locator(".local-ai-panel .badge-green").count() >= 1, "gateway should be online"
            page.wait_for_timeout(500)
            shot("01-models-local-panel.png")
            step("models local panel")

            # test connection on local Qwen3
            first = local_cards.first
            first.get_by_role("button", name="测试连接").click()
            page.wait_for_selector(".model-card-local .test-result", timeout=20000)
            test_text = page.locator(".model-card-local .test-result").first.inner_text()
            print("local test result:", test_text.replace("\n", " | ")[:160])
            assert "成功" in test_text, f"local connection test failed: {test_text}"
            shot("02-models-local-test.png")
            step("models local connection test")

            # ---------- 2. Image Studio: Tiny-SD text2img + img2img + Qwen3-VL vision ----------
            page.goto(BASE + "/images", wait_until="domcontentloaded")
            page.wait_for_selector(".image-layout", timeout=15000)
            page.wait_for_selector(".vision-grid", timeout=15000)
            page.wait_for_timeout(800)
            assert page.locator(".alert-warn").count() == 0, "image model should be ready via built-in Tiny-SD"
            gen_btn = page.locator(".image-form .btn-primary")
            page.fill(".image-form textarea", "清晨的杭州西湖断桥，薄雾与柳树，一位背包旅行者沿白堤行走，柔和侧光，写实旅行摄影")
            page.wait_for_function(
                """() => { const b = document.querySelector('.image-form .btn-primary'); return b && !b.disabled; }""",
                timeout=15000,
            )
            shot("03-images-ready.png")
            step("image studio ready")

            before = page.locator(".gallery-card").count()
            gen_btn.click()
            page.wait_for_function(
                "(n) => document.querySelectorAll('.gallery-card').length > n", arg=before, timeout=150000
            )
            page.wait_for_function(
                """() => { const img = document.querySelector('.gallery-card img'); return img && img.complete && img.naturalWidth > 0; }""",
                timeout=30000,
            )
            first_src = page.locator(".gallery-card img").first.get_attribute("src")
            first_meta = page.locator(".gallery-card .gallery-meta").first.inner_text()
            print("text2img:", first_src, "|", first_meta.replace("\n", " ")[:120])
            shot("04-image-text2img.png")
            step("image text2img (Tiny-SD)")

            # reference image -> img2img
            page.locator(".image-form input[type=file]").set_input_files(str(ICON))
            page.wait_for_selector(".ref-preview", timeout=8000)
            page.fill(".image-form textarea", "把这张图改绘成水彩旅行手账插画风格，保留主体构图，柔和暖色")
            before = page.locator(".gallery-card").count()
            gen_btn.click()
            page.wait_for_function(
                "(n) => document.querySelectorAll('.gallery-card').length > n", arg=before, timeout=150000
            )
            page.wait_for_function(
                """() => { const img = document.querySelector('.gallery-card img'); return img && img.complete && img.naturalWidth > 0; }""",
                timeout=30000,
            )
            print("img2img:", page.locator(".gallery-card img").first.get_attribute("src"))
            shot("05-image-img2img.png")
            step("image img2img with reference (Tiny-SD)")

            # vision understanding
            page.locator(".vision-grid input[type=file]").set_input_files(str(ICON))
            page.wait_for_timeout(500)
            page.locator(".vision-grid textarea").fill("请描述这张图片的主体、风格和主色调，用两句话回答。")
            page.get_by_role("button", name="开始理解").click()
            page.wait_for_selector(".vision-result .rich-text", timeout=90000)
            vision_text = page.locator(".vision-result .rich-text").inner_text()
            vision_badges = page.locator(".vision-result .badge").all_inner_texts()
            print("vision:", " / ".join(vision_badges), "|", vision_text.replace("\n", " ")[:200])
            assert len(vision_text.strip()) >= 6, "vision result empty"
            shot("06-vision-understanding.png")
            step("vision understanding (Qwen3-VL)")

            # ---------- 3. Trip via API (rules only for speed) + audio guide + assistant ----------
            trip = page.evaluate(
                """async () => {
                    const token = localStorage.getItem('atp_token');
                    const res = await fetch('/api/trips', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + token },
                        body: JSON.stringify({ prompt: '我准备去杭州玩三天，预算每人1500元，喜欢本地美食，不想太商业化，节奏轻松', use_ai: false })
                    });
                    const data = await res.json();
                    if (!res.ok) throw new Error(JSON.stringify(data));
                    return data;
                }"""
            )
            trip_id = trip["id"]
            plan_id = (trip.get("plans") or [{}])[0].get("id")
            print("trip created:", trip_id, "plan:", plan_id, "plans:", len(trip.get("plans") or []))
            assert trip_id and plan_id

            page.goto(f"{BASE}/trips/{trip_id}/itinerary", wait_until="domcontentloaded")
            page.wait_for_selector(".timeline", timeout=20000)
            page.wait_for_timeout(600)
            page.get_by_role("button", name=re.compile("生成当天语音导览")).click()
            page.wait_for_selector(".modal-panel", timeout=10000)
            page.wait_for_timeout(300)
            narration = page.locator(".modal-panel textarea").input_value()
            print("narration preview:", narration.replace("\n", " ")[:90], "| length:", len(narration))
            assert len(narration) > 20, "narration should be prefilled from itinerary"
            page.locator(".modal-panel").get_by_role("button", name="生成语音").click()
            page.wait_for_selector(".audio-result audio", timeout=90000)
            audio_info = page.evaluate(
                """() => { const a = document.querySelector('.audio-result audio'); return { src: a ? a.src.slice(0, 24) : '', dur: a ? a.duration : 0 }; }"""
            )
            print("audio:", audio_info)
            assert audio_info["src"].startswith("blob:"), "audio blob URL expected"
            shot("07-audio-guide.png")
            page.locator(".modal-panel button.btn", has_text="关闭").click()
            page.wait_for_timeout(400)
            step("itinerary audio guide (Piper)")

            # assistant with local default model
            page.goto(f"{BASE}/assistant?tripId={trip_id}", wait_until="domcontentloaded")
            page.wait_for_selector(".chat-panel", timeout=15000)
            page.wait_for_timeout(1200)
            page.fill(".chat-composer textarea", "这个行程一共几天？请用一句话回答。")
            page.click(".chat-send")
            page.wait_for_function(
                """() => { const nodes = Array.from(document.querySelectorAll('.chat-msg.chat-assistant')); if (!nodes.length) return false; const last = nodes[nodes.length - 1]; return !last.querySelector('.typing') && last.innerText.trim().length > 4; }""",
                timeout=60000,
            )
            replies = page.locator(".chat-msg.chat-assistant").all_inner_texts()
            print("assistant reply:", replies[-1].replace("\n", " ")[:180])
            shot("08-assistant-local-model.png")
            step("assistant chat with local Qwen3")

            # ---------- 4. Knowledge: add items, fast search, BGE deep search ----------
            page.goto(BASE + "/knowledge", wait_until="domcontentloaded")
            page.wait_for_selector(".kb-layout", timeout=15000)
            page.wait_for_timeout(900)

            def add_item(title: str, content: str, dest: str, typ: str, tags: str):
                page.get_by_role("button", name="新增记录").click()
                page.wait_for_selector(".modal-panel", timeout=8000)
                page.fill(".modal-panel input[placeholder*='大马弄']", title)
                page.fill(".modal-panel textarea", content)
                page.fill(".modal-panel input[placeholder='如 杭州']", dest)
                page.locator(".modal-panel select").first.select_option(typ)
                page.fill(".modal-panel input[placeholder*='早餐、本地']", tags)
                page.get_by_role("button", name="保存记录").click()
                page.wait_for_function("() => !document.querySelector('.modal-panel')", timeout=10000)
                page.wait_for_timeout(600)

            add_item("大马弄早餐", "杭州本地人常去的早餐街，葱包桧、素烧鹅和咸豆浆很地道，早上七点前人少。", "杭州", "restaurant", "早餐、本地、性价比")
            add_item("龙井村茶园散步", "西湖边的龙井村，茶园步道安静，适合下午慢慢走，避开旅行团。", "杭州", "poi", "茶园、安静、散步")
            add_item("青岛海边安静酒店", "青岛八大关附近的小酒店，步行到海边五分钟，晚上很安静。", "青岛", "note", "海边、安静、酒店")
            print("kb cards:", page.locator(".kb-card").count())
            shot("09-knowledge-fast.png")
            step("knowledge add items")

            # turn on BGE deep search
            page.wait_for_function(
                """() => { const btns = Array.from(document.querySelectorAll('.filter-bar button')); const b = btns.find(x => x.innerText.includes('本地 BGE 深度检索')); return b && !b.getAttribute('style'); }""",
                timeout=15000,
            )
            page.locator(".filter-bar button", has_text="本地 BGE 深度检索").click()
            page.wait_for_timeout(300)
            page.fill(".search-box input", "本地人爱去的早餐")
            page.wait_for_function(
                """() => { const el = document.body.innerText; return el.includes('已使用内置本地 BGE 中文向量') || el.includes('已自动回退到快速哈希向量'); }""",
                timeout=150000,
            )
            page.wait_for_timeout(500)
            body_text = page.locator(".kb-layout").inner_text()
            deep_line = [ln for ln in body_text.split("\n") if "BGE" in ln or "哈希向量" in ln]
            print("deep search note:", " | ".join(deep_line)[:200])
            titles = page.locator(".kb-card .kb-title").all_inner_texts()
            print("deep search order:", titles[:5])
            assert any("BGE" in ln and "已使用" in ln for ln in deep_line), "deep search did not use BGE (fallback?)"
            assert titles and "早餐" in titles[0], f"expected 大马弄早餐 ranked first, got {titles[:3]}"
            shot("10-knowledge-deep-search.png")
            step("knowledge BGE deep search")

            # ---------- 5. Mobile spot checks ----------
            mctx = browser.new_context(viewport={"width": 390, "height": 844}, locale="zh-CN", storage_state=ctx.storage_state(), is_mobile=True, has_touch=True)
            mpage = mctx.new_page()
            mpage.goto(BASE + "/models", wait_until="domcontentloaded")
            mpage.wait_for_selector(".local-ai-panel", timeout=15000)
            mpage.wait_for_timeout(900)
            mpage.screenshot(path=str(OUT / "11-mobile-models.png"))
            mpage.goto(BASE + "/images", wait_until="domcontentloaded")
            mpage.wait_for_selector(".vision-grid", timeout=15000)
            mpage.wait_for_timeout(900)
            mpage.screenshot(path=str(OUT / "12-mobile-images.png"))
            mctx.close()
            print("mobile screenshots saved")

            total_console = sum(len(s["console_errors"]) for s in steps)
            total_page = sum(len(s["page_errors"]) for s in steps)
            print(f"\nDONE. steps={len(steps)} console_errors={total_console} page_errors={total_page}")
            for s in steps:
                for e in s["console_errors"]:
                    print("  [console]", s["step"], "::", e[:240])
                for e in s["page_errors"]:
                    print("  [pageerror]", s["step"], "::", e[:240])
            return 0 if total_page == 0 else 2
        except Exception as exc:
            print("FAILED:", exc)
            traceback.print_exc()
            shot("99-failure.png")
            step("FAILURE")
            for e in console_errors:
                print("  [console]", e[:300])
            for e in page_errors:
                print("  [pageerror]", e[:300])
            return 1
        finally:
            browser.close()


if __name__ == "__main__":
    sys.exit(main())
