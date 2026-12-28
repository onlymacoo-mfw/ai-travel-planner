"""Browser-driven UI smoke test using Playwright + locally installed Chrome/Edge."""
from __future__ import annotations

import json
import os
import re
import sys
import time
import traceback
from pathlib import Path

from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

BASE = os.environ.get("ATP_UI_BASE", "http://127.0.0.1:8765")
OUT = Path(os.environ.get("ATP_UI_OUT", Path(__file__).resolve().parent.parent / "data" / "ui-shots"))
OUT.mkdir(parents=True, exist_ok=True)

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
    errors: list[str] = []
    steps: list[dict] = []
    exe = find_browser()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, executable_path=exe, args=["--no-sandbox", "--disable-dev-shm-usage"])
        ctx = browser.new_context(viewport={"width": 1440, "height": 920}, locale="zh-CN")
        page = ctx.new_page()
        page.set_default_timeout(15000)
        console_errors: list[str] = []
        page_errors: list[str] = []

        def on_console(msg):
            if msg.type == "error":
                text = msg.text
                if "tile.openstreetmap" in text or "ERR_" in text and "net::" in text:
                    return
                console_errors.append(text[:400])

        page.on("console", on_console)
        page.on("pageerror", lambda err: page_errors.append(str(err)[:600]))

        def shot(name: str):
            try:
                page.screenshot(path=str(OUT / name), full_page=False)
            except Exception as e:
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

        try:
            page.goto(BASE + "/login", wait_until="domcontentloaded")
            page.wait_for_selector(".login-card", timeout=15000)
            page.wait_for_timeout(500)
            shot("01-login.png")
            step("login page")

            # Register first admin if needed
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
            page.wait_for_timeout(1200)
            shot("02-dashboard.png")
            step("dashboard")

            # Planner from sidebar
            page.click("a.nav-link[href='/planner']")
            page.wait_for_selector("textarea.prompt-area", timeout=10000)
            prompt = "我准备元旦和三个朋友去杭州玩三天，预算每人1500元，希望体验当地特色美食，不想去太商业化的网红景点，希望路线合理，不要每天走太多路。"
            page.fill("textarea.prompt-area", prompt)
            page.get_by_role("button", name="仅解析需求").click()
            page.wait_for_selector(".parsed-panel", timeout=20000)
            page.wait_for_timeout(600)
            shot("03-planner-parsed.png")
            step("planner parsed")

            page.get_by_role("button", name="生成 3 套方案").click()
            page.wait_for_url("**/trips/*", timeout=90000)
            page.wait_for_selector(".plan-card", timeout=20000)
            page.wait_for_timeout(800)
            shot("04-trip-plans.png")
            step("trip plans")
            plan_count = page.locator(".plan-card").count()
            print("plan cards:", plan_count)

            # itinerary
            page.locator(".plan-card").first.get_by_role("button", name="查看行程").click()
            page.wait_for_url("**/itinerary", timeout=15000)
            page.wait_for_selector(".timeline", timeout=15000)
            page.wait_for_timeout(700)
            shot("05-itinerary.png")
            step("itinerary")

            # add POI modal
            page.get_by_role("button", name="添加景点").click()
            page.wait_for_selector(".poi-pick-list", timeout=15000)
            page.wait_for_timeout(400)
            shot("06-add-poi-modal.png")
            step("add poi modal")
            page.locator(".modal-panel .icon-btn").first.click()
            page.wait_for_timeout(300)

            # map
            page.click("a.trip-tab[href$='/map']")
            page.wait_for_selector(".leaflet-container", timeout=15000)
            page.wait_for_timeout(4000)
            shot("07-map.png")
            step("map")

            # budget
            page.click("a.trip-tab[href$='/budget']")
            page.wait_for_selector(".budget-top", timeout=15000)
            page.wait_for_timeout(800)
            page.get_by_role("button", name="记录一笔消费").first.click()
            page.wait_for_selector(".modal-panel", timeout=8000)
            page.fill(".modal-panel input[placeholder*='楼外楼']", "西湖边午餐")
            page.fill(".modal-panel input[placeholder='0.00']", "320")
            shot("08-budget-modal.png")
            page.get_by_role("button", name="保存消费").click()
            page.wait_for_timeout(1200)
            shot("09-budget.png")
            step("budget with expense")

            # back to plans, fusion + export + share
            page.click("a.trip-tab[href$='/trips/' ]") if False else page.locator(".trip-tab").first.click()
            page.wait_for_selector(".plan-card", timeout=15000)
            chips = page.locator(".plan-card .chip-button")
            chips.nth(0).click()
            chips.nth(1).click()
            page.get_by_role("button", name="生成融合方案").click()
            page.wait_for_timeout(3000)
            shot("10-trip-fused.png")
            step("fusion")
            print("plan cards after fuse:", page.locator(".plan-card").count())

            # export
            page.get_by_role("button", name="导出攻略").click()
            page.wait_for_selector(".modal-panel", timeout=8000)
            with page.expect_download(timeout=20000) as dl:
                page.locator(".modal-panel .pick-row").first.get_by_role("button", name="导出").click()
            d = dl.value
            save_path = OUT / ("export_" + d.suggested_filename)
            d.save_as(str(save_path))
            print("downloaded:", d.suggested_filename, save_path.stat().st_size)
            page.wait_for_timeout(600)
            page.locator(".modal-panel .icon-btn").first.click()
            page.wait_for_timeout(300)
            step("export pdf")

            # share modal
            page.get_by_role("button", name="扫码分享 / 协作").click()
            page.wait_for_selector(".qr-grid", timeout=10000)
            page.wait_for_timeout(600)
            toggle = page.get_by_role("button", name="开启公开分享")
            if toggle.count() > 0:
                toggle.click()
                page.wait_for_timeout(1800)
            shot("11-share-modal.png")
            step("share modal")
            share_url = ""
            url_box = page.locator(".qr-url").nth(1)
            if url_box.count() > 0:
                share_url = url_box.inner_text().strip()
            print("share url:", share_url)
            page.locator(".modal-panel .icon-btn").first.click()
            page.wait_for_timeout(300)

            # assistant page
            current_trip_url = page.url.split("/trips/")[1].split("/")[0]
            page.goto(f"{BASE}/assistant?tripId={current_trip_url}", wait_until="domcontentloaded")
            page.wait_for_selector(".chat-panel", timeout=15000)
            page.wait_for_timeout(1500)
            page.fill(".chat-composer textarea", "把第二天的行程和第三天交换一下")
            page.click(".chat-send")
            page.wait_for_selector(".chat-action", timeout=20000)
            page.wait_for_timeout(800)
            shot("12-assistant.png")
            step("assistant swap")
            print("assistant reply action:", page.locator(".chat-action").last.inner_text()[:120])

            # destinations
            page.goto(BASE + "/destinations", wait_until="domcontentloaded")
            page.wait_for_selector(".dest-card", timeout=15000)
            page.wait_for_timeout(600)
            shot("13-destinations.png")
            page.locator(".dest-card").first.click()
            page.wait_for_selector(".dest-hero", timeout=15000)
            page.wait_for_timeout(600)
            shot("14-destination-detail.png")
            step("destination detail")
            page.get_by_role("button", name="实时联网研究").first.click()
            page.wait_for_timeout(1800)
            page.get_by_role("button", name=__import__("re").compile("执行实时联网研究|重新执行实时研究")).click()
            page.wait_for_selector(".research-summary", timeout=90000)
            page.wait_for_timeout(800)
            shot("15-destination-research.png")
            step("destination live research")

            # knowledge
            page.goto(BASE + "/knowledge", wait_until="domcontentloaded")
            page.wait_for_selector(".kb-layout", timeout=15000)
            page.wait_for_timeout(800)
            page.get_by_role("button", name="新增记录").click()
            page.wait_for_selector(".modal-panel", timeout=8000)
            page.fill(".modal-panel input[placeholder*='大马弄']", "大马弄早餐")
            page.fill(".modal-panel textarea", "本地人常去的早餐街，葱包桧和素烧鹅不错，早点去。")
            page.fill(".modal-panel input[placeholder='如 杭州']", "杭州")
            page.locator(".modal-panel select").first.select_option("restaurant")
            page.fill(".modal-panel input[placeholder*='早餐、本地']", "早餐、本地、性价比")
            page.get_by_role("button", name="保存记录").click()
            page.wait_for_timeout(1500)
            shot("16-knowledge.png")
            step("knowledge create")

            # images
            page.goto(BASE + "/images", wait_until="domcontentloaded")
            page.wait_for_selector(".image-layout", timeout=15000)
            page.wait_for_timeout(800)
            shot("17-images.png")
            step("image studio")

            # models
            page.goto(BASE + "/models", wait_until="domcontentloaded")
            page.wait_for_selector(".models-note", timeout=15000)
            page.wait_for_timeout(1000)
            shot("18-models-empty.png")
            page.get_by_role("button", name="添加模型供应商").click()
            page.wait_for_selector(".modal-panel", timeout=8000)
            page.locator(".preset-btn", has_text="DeepSeek").click()
            page.fill(".modal-panel input[placeholder='如 DeepSeek 主账号']", "本地测试错误地址")
            page.fill(".modal-panel input[placeholder='粘贴你的 API Key']", "test-not-real-key-12345678")
            page.fill(".modal-panel input[placeholder*='deepseek-chat']", "deepseek-chat")
            page.locator(".modal-panel input[placeholder='例如 https://api.deepseek.com/v1']").fill("http://127.0.0.1:11434/v1")
            shot("19-model-modal.png")
            page.get_by_role("button", name="保存模型配置").click()
            page.wait_for_timeout(1200)
            # expect error toast for SSRF
            toasts = page.locator(".toast-text").all_inner_texts()
            print("model save toast:", toasts[-1] if toasts else "none")
            step("models add (SSRF expected)")
            if page.locator(".modal-panel").count() > 0:
                page.locator(".modal-panel .icon-btn").first.click()

            # settings
            page.goto(BASE + "/settings", wait_until="domcontentloaded")
            page.wait_for_selector(".settings-layout", timeout=15000)
            page.wait_for_timeout(800)
            shot("20-settings-profile.png")
            page.locator(".settings-nav button", has_text="服务配置").click()
            page.wait_for_timeout(800)
            shot("21-settings-services.png")
            page.locator(".settings-nav button", has_text="插件机制").click()
            page.wait_for_timeout(800)
            shot("22-settings-plugins.png")
            page.locator(".settings-nav button", has_text="关于系统").click()
            page.wait_for_timeout(600)
            step("settings tabs")

            # mobile responsive
            mctx = browser.new_context(viewport={"width": 390, "height": 844}, locale="zh-CN", storage_state=ctx.storage_state(), is_mobile=True, has_touch=True)
            mpage = mctx.new_page()
            mpage.goto(f"{BASE}/trips/{current_trip_url}/itinerary", wait_until="domcontentloaded")
            mpage.wait_for_selector(".timeline", timeout=15000)
            mpage.wait_for_timeout(800)
            mpage.screenshot(path=str(OUT / "23-mobile-itinerary.png"))
            mpage.goto(BASE + "/", wait_until="domcontentloaded")
            mpage.wait_for_timeout(1000)
            mpage.screenshot(path=str(OUT / "24-mobile-dashboard.png"))
            mctx.close()
            step("mobile screenshots")

            # public guide in incognito
            if share_url:
                pctx = browser.new_context(viewport={"width": 390, "height": 844}, locale="zh-CN", is_mobile=True)
                ppage = pctx.new_page()
                ppage.goto(share_url, wait_until="domcontentloaded")
                ppage.wait_for_selector(".public-hero", timeout=15000)
                ppage.wait_for_timeout(1000)
                ppage.screenshot(path=str(OUT / "25-public-guide-mobile.png"))
                pctx.close()
                step("public guide mobile")

            print("\nDONE. steps:", len(steps))
            # aggregate errors
            total_console = sum(len(s["console_errors"]) for s in steps)
            total_page = sum(len(s["page_errors"]) for s in steps)
            print("TOTAL console errors:", total_console, "page errors:", total_page)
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
