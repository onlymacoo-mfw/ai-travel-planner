"""Live web search adapters and source credibility classification.

Default keyless provider: 360 Search (so.com) HTML results → real destination URLs
via resolving redirect pages. Bing RSS remains as a fallback; Tavily / Serper /
Bocha are supported when the user configures API keys in system settings.
"""
from __future__ import annotations

import asyncio
import html
import logging
import re
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx
from defusedxml import ElementTree as SafeET

from ..db import now_iso
from ..net import URLNotAllowed, safe_request, validate_public_url
from .settings_service import get_search_key, load_raw

logger = logging.getLogger(__name__)

TIER_LABELS = {
    1: "第一优先级 · 官方来源",
    2: "第二优先级 · 权威平台",
    3: "第三优先级 · 社区与百科",
    4: "第四优先级 · 自媒体",
}

BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.6",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

OFFICIAL_DOMAINS = (
    "gov.cn", "gov", "dpm.org.cn", "bmy.com.cn", "chnmuseum.cn", "mct.gov.cn",
)
TIER2_DOMAINS = (
    "amap.com", "map.baidu.com", "ctrip.com", "qunar.com", "ly.com", "fliggy.com", "tuniu.com",
    "meituan.com", "dianping.com", "12306.cn", "people.com.cn", "xinhuanet.com", "cctv.com",
    "chinanews.com.cn", "thepaper.cn", "bendibao.com",
)
# Specific community / encyclopedia domains are checked BEFORE tier-2 broad domains
# so that e.g. baike.baidu.com is classified as community/encyclopedia, not a map/platform.
TIER3_DOMAINS = (
    "mafengwo.cn", "qyer.com", "zhihu.com", "wikipedia.org", "baike.baidu.com", "baike.so.com",
    "sohu.com", "163.com", "ifeng.com", "sina.com.cn", "sina.cn", "qq.com", "news.qq.com",
    "jianshu.com", "douban.com", "360kuai.com", "wenku.so.com",
)
TIER4_DOMAINS = (
    "xiaohongshu.com", "xhslink.com", "douyin.com", "iesdouyin.com", "kuaishou.com",
    "bilibili.com", "weibo.com", "toutiao.com", "baijiahao.baidu.com", "mbd.baidu.com",
    "360doc.com",
)


class SearchError(RuntimeError):
    pass


def _domain_matches(domain: str, suffix: str) -> bool:
    suffix = suffix.lower()
    return domain == suffix or domain.endswith("." + suffix)


def classify_source(url: str, title: str = "") -> dict[str, Any]:
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        host = ""
    tier = 3
    category = "社区与百科"
    if any(_domain_matches(host, d) for d in OFFICIAL_DOMAINS):
        tier, category = 1, "政府/官方机构"
    elif any(_domain_matches(host, d) for d in TIER4_DOMAINS):
        tier, category = 4, "短视频/自媒体"
    elif any(_domain_matches(host, d) for d in TIER3_DOMAINS):
        tier, category = 3, "百科/社区/论坛"
    elif any(_domain_matches(host, d) for d in TIER2_DOMAINS):
        tier, category = 2, "旅游平台/地图/权威媒体"
    elif "so.com" in host and title and ("AI" in title or "ai.so.com" in url):
        tier, category = 3, "搜索聚合内容（需核实）"
    if tier == 1 and title and ("广告" in title or "推广" in title):
        tier, category = 3, "疑似推广内容"
    return {
        "domain": host,
        "source_tier": tier,
        "tier_label": TIER_LABELS[tier],
        "source_category": category,
        "credibility_score": {1: 5, 2: 4, 3: 3, 4: 2}[tier],
    }


def _clean_text(raw: str | None) -> str:
    text = html.unescape(raw or "")
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _valid_http_url(url: str) -> bool:
    try:
        parts = urlsplit(url)
        return parts.scheme in {"http", "https"} and bool(parts.netloc)
    except ValueError:
        return False


def _normalize_result(title: str, url: str, snippet: str, published: str = "", provider: str = "") -> dict[str, Any] | None:
    url = (url or "").strip()
    if not url or not _valid_http_url(url):
        return None
    title = _clean_text(title)[:200]
    snippet = _clean_text(snippet)[:500]
    if not title:
        return None
    info = classify_source(url, title)
    return {
        "title": title,
        "url": url,
        "snippet": snippet,
        "published": (published or "")[:40],
        "provider": provider,
        **info,
    }


async def _bing_rss(ctx: Any, query: str, max_results: int) -> list[dict[str, Any]]:
    resp = await safe_request(
        ctx, "GET", "https://www.bing.com/search",
        params={"format": "rss", "q": query, "setlang": "zh-Hans", "cc": "CN", "count": max_results},
        headers=BROWSER_HEADERS, timeout=18, max_bytes=2_000_000,
    )
    if resp.status_code >= 400:
        raise SearchError(f"Bing 搜索返回 HTTP {resp.status_code}")
    try:
        # defusedxml rejects DTD / entity expansion; response size is capped by safe_request.
        root = SafeET.fromstring(resp.content)
    except Exception as exc:
        raise SearchError("Bing 搜索返回内容无法解析") from exc
    results: list[dict[str, Any]] = []
    for item in root.findall(".//item"):
        normalized = _normalize_result(
            item.findtext("title") or "", item.findtext("link") or "",
            item.findtext("description") or "", item.findtext("pubDate") or "", "bing_rss",
        )
        if normalized:
            results.append(normalized)
        if len(results) >= max_results:
            break
    return results


# ---------------- Baidu web search (keyless default) ----------------

BAIDU_SKIP_TITLE_WORDS = ("百度App", "百度一下", "相关搜索", "大家还在搜", "为您推荐", "扫码下载", "广告", "推广")


def _extract_baidu_summary(chunk: str) -> str:
    cleaned = re.sub(r"<script.*?</script>|<style.*?</style>", " ", chunk, flags=re.S)
    # Prefer explicit summary containers used by Baidu's result cards.
    patterns = (
        r'<div[^>]*class="[^"]*(?:c-abstract|content-right|cosc-text|summary-text|line-clamp-2|line-clamp-3)[^"]*"[^>]*>(.*?)</div>',
        r'<span[^>]*class="[^"]*(?:c-abstract|content-right|cosc-text|summary-text|line-clamp-2)[^"]*"[^>]*>(.*?)</span>',
        r'<p[^>]*class="[^"]*(?:c-abstract|content|summary)[^"]*"[^>]*>(.*?)</p>',
    )
    for pat in patterns:
        for match in re.finditer(pat, cleaned, re.S):
            text = _clean_text(match.group(1))
            if len(text) >= 18 and "function" not in text and "var " not in text[:10]:
                return text
    text = _clean_text(cleaned)
    text = re.sub(r"(百度快照|百度快照|收藏|分享|复制链接|举报|反馈)\s*", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:400]


def _parse_baidu_html(page_html: str, max_items: int = 20) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    seen_links: set[str] = set()
    seen_titles: set[str] = set()
    headings = list(re.finditer(r"<h3[^>]*>(.*?)</h3>", page_html, re.S))
    for idx, heading in enumerate(headings):
        inner = heading.group(1)
        anchor = re.search(r'<a[^>]*?href="([^"]+)"[^>]*>(.*?)</a>', inner, re.S)
        if not anchor:
            continue
        href = html.unescape(anchor.group(1)).strip()
        if "baidu.com/link" not in href:
            continue
        title = _clean_text(anchor.group(2))
        if len(title) < 4 or any(word in title for word in BAIDU_SKIP_TITLE_WORDS):
            continue
        if href in seen_links or title in seen_titles:
            continue
        next_start = headings[idx + 1].start() if idx + 1 < len(headings) else len(page_html)
        chunk = page_html[heading.end(): min(next_start, heading.end() + 6500)]
        snippet = _extract_baidu_summary(chunk)
        seen_links.add(href)
        seen_titles.add(title)
        items.append({"title": title[:200], "href": href, "snippet": snippet[:500]})
        if len(items) >= max_items:
            break
    return items


async def _resolve_baidu_redirect(ctx: Any, href: str) -> str | None:
    """Baidu result links answer with a 302 Location; resolve without fetching the target page."""
    try:
        resp = await safe_request(
            ctx, "GET", href, headers=BROWSER_HEADERS, timeout=8, max_bytes=80_000,
            max_redirects=0, follow_redirects=False,
        )
    except (URLNotAllowed, httpx.HTTPError, ValueError):
        return None
    if resp.status_code in (301, 302, 303, 307, 308):
        location = resp.headers.get("location")
        if not location:
            return None
        target = urljoin(href, location)
        try:
            validate_public_url(target)
        except URLNotAllowed:
            return None
        host = (urlsplit(target).hostname or "").lower()
        if host.endswith("baidu.com") and "baidu.com/link" in target:
            return None
        return target
    text = resp.text[:3000]
    match = re.search(r'location\.replace\(\s*["\']([^"\']+)["\']\s*\)', text) or re.search(r"URL='([^']+)'", text)
    if match:
        target = html.unescape(match.group(1)).strip()
        try:
            validate_public_url(target)
            return target
        except URLNotAllowed:
            return None
    return None


async def _baidu(ctx: Any, query: str, max_results: int) -> list[dict[str, Any]]:
    try:
        resp = await safe_request(
            ctx, "GET", "https://www.baidu.com/s",
            params={"wd": query, "rn": str(max_results + 3)}, headers=BROWSER_HEADERS,
            timeout=20, max_bytes=3_500_000,
        )
    except URLNotAllowed as exc:
        raise SearchError(f"百度搜索请求被安全策略拦截：{exc}") from exc
    except httpx.TimeoutException as exc:
        raise SearchError("百度搜索超时，请稍后重试") from exc
    except httpx.HTTPError as exc:
        raise SearchError(f"百度搜索网络错误：{type(exc).__name__}") from exc
    if resp.status_code >= 400:
        raise SearchError(f"百度搜索返回 HTTP {resp.status_code}")
    raw_items = _parse_baidu_html(resp.text, max_results * 2 + 2)
    if not raw_items:
        raise SearchError("百度搜索未返回可解析的结果")
    sem = asyncio.Semaphore(6)

    async def finalize(item: dict[str, Any]) -> dict[str, Any] | None:
        real = item["href"]
        async with sem:
            resolved = await _resolve_baidu_redirect(ctx, item["href"])
        if resolved:
            real = resolved
        normalized = _normalize_result(item["title"], real, item["snippet"], "", "baidu")
        if not normalized:
            return None
        if "baidu.com/link" in real:
            # Redirect couldn't be resolved: don't misclassify it as a platform; mark low-confidence.
            normalized.update({
                "domain": "baidu.com/link（来源域名未解析）", "source_tier": 3,
                "tier_label": TIER_LABELS[3], "source_category": "搜索结果（来源域名未解析，需核实）", "credibility_score": 3,
            })
        return normalized

    finalized = await asyncio.gather(*(finalize(it) for it in raw_items[: max_results]))
    return [r for r in finalized if r][:max_results]


# ---------------- 360 Search (keyless alternative) ----------------

def _parse_so360_html(page_html: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    chunks = re.split(r'<li[^>]+class="res-list', page_html)[1:]
    for chunk in chunks:
        h3 = re.search(r'<h3[^>]*class="res-title[^"]*"[^>]*>(.*?)</h3>', chunk, re.S)
        if not h3:
            continue
        block = h3.group(1)
        anchor = re.search(r'<a[^>]*?href="([^"]+)"[^>]*>(.*?)</a>', block, re.S)
        if not anchor:
            continue
        href = html.unescape(anchor.group(1)).strip()
        title = _clean_text(anchor.group(2))
        if not href or not title:
            continue
        md = re.search(r'data-mdurl="([^"]+)"', block)
        direct = html.unescape(md.group(1)).strip() if md else href
        summary = (
            re.search(r'<span[^>]*data-result-summary[^>]*>(.*?)</span>', chunk, re.S)
            or re.search(r'<p class="res-desc[^"]*"[^>]*>(.*?)</p>', chunk, re.S)
            or re.search(r'<p class="res-rich[^"]*"[^>]*>(.*?)</p>', chunk, re.S)
        )
        snippet = _clean_text(summary.group(1)) if summary else ""
        date_match = re.search(r'<span class="g-c-gray"[^>]*>(.*?)</span>', chunk, re.S)
        date_text = _clean_text(date_match.group(1)).strip(" -") if date_match else ""
        if date_text and snippet and not snippet.startswith(date_text):
            snippet = f"{date_text} - {snippet}"
        cite = re.search(r'<p class="g-linkinfo[^"]*".*?<cite>(.*?)</cite>', chunk, re.S)
        domain_hint = _clean_text(cite.group(1)) if cite else ""
        items.append({"title": title[:200], "href": href, "direct": direct, "snippet": snippet[:500], "domain_hint": domain_hint})
    return items


async def _resolve_so_redirect(ctx: Any, href: str) -> str | None:
    """so.com/link pages are tiny HTML pages with location.replace(<real url>)."""
    try:
        resp = await safe_request(ctx, "GET", href, headers=BROWSER_HEADERS, timeout=10, max_bytes=80_000, max_redirects=1)
    except (URLNotAllowed, httpx.HTTPError, ValueError):
        return None
    if resp.status_code >= 400:
        return None
    text = resp.text
    match = re.search(r'location\.replace\(\s*["\']([^"\']+)["\']\s*\)', text)
    if not match:
        match = re.search(r'URL=[\'"]([^\'"]+)', text, re.I)
    if not match:
        return None
    real = html.unescape(match.group(1)).strip()
    parts = urlsplit(real)
    if parts.scheme in ("http", "https") and parts.netloc and "so.com" not in (parts.hostname or ""):
        return real
    return None


async def _so360(ctx: Any, query: str, max_results: int) -> list[dict[str, Any]]:
    raw_items: list[dict[str, Any]] = []
    seen_href: set[str] = set()
    for pn in ("1", "2"):
        try:
            resp = await safe_request(
                ctx, "GET", "https://www.so.com/s",
                params={"q": query, "pn": pn}, headers=BROWSER_HEADERS, timeout=18, max_bytes=2_800_000,
            )
        except URLNotAllowed as exc:
            raise SearchError(f"360 搜索请求被安全策略拦截：{exc}") from exc
        except httpx.TimeoutException as exc:
            if raw_items:
                break
            raise SearchError("360 搜索超时，请稍后重试") from exc
        except httpx.HTTPError as exc:
            if raw_items:
                break
            raise SearchError(f"360 搜索网络错误：{type(exc).__name__}") from exc
        if resp.status_code >= 400:
            if raw_items:
                break
            raise SearchError(f"360 搜索返回 HTTP {resp.status_code}")
        for item in _parse_so360_html(resp.text):
            key = item["direct"].split("#")[0]
            if key in seen_href:
                continue
            seen_href.add(key)
            raw_items.append(item)
        if len(raw_items) >= max_results:
            break
        await asyncio.sleep(0.2)

    if not raw_items:
        raise SearchError("360 搜索未返回可解析的结果")

    sem = asyncio.Semaphore(6)

    async def finalize(item: dict[str, Any]) -> dict[str, Any] | None:
        real = item["direct"]
        if not _valid_http_url(real):
            real = item["href"]
        async with sem:
            if "so.com/link" in real:
                resolved = await _resolve_so_redirect(ctx, real)
                if resolved:
                    real = resolved
        normalized = _normalize_result(item["title"], real, item["snippet"], "", "so360")
        if not normalized:
            return None
        # If the redirect could not be resolved, classify by the visible source domain shown by 360.
        if "so.com/link" in real and item.get("domain_hint"):
            hint = re.sub(r"[^A-Za-z0-9.\-:]", "", item["domain_hint"]).strip(".:")
            if hint and "." in hint:
                info = classify_source(f"https://{hint}/", item["title"])
                normalized.update(info)
        # Drop low-signal result types that cannot be cross-checked.
        if normalized["domain"] in ("hao.360.com", "ranks.hao.360.com", "tv.360kan.com"):
            return None
        return normalized

    finalized = await asyncio.gather(*(finalize(it) for it in raw_items[: max_results * 2 + 2]))
    return [r for r in finalized if r][:max_results]


async def _tavily(ctx: Any, query: str, max_results: int, key: str) -> list[dict[str, Any]]:
    resp = await safe_request(
        ctx, "POST", "https://api.tavily.com/search",
        headers={"Content-Type": "application/json"},
        json_body={"api_key": key, "query": query, "max_results": max_results, "search_depth": "basic"},
        timeout=25, max_bytes=2_000_000,
    )
    if resp.status_code >= 400:
        raise SearchError(f"Tavily 搜索返回 HTTP {resp.status_code}")
    data = resp.json()
    results = []
    for item in data.get("results", [])[:max_results]:
        if isinstance(item, dict):
            normalized = _normalize_result(item.get("title", ""), item.get("url", ""), item.get("content", ""), item.get("published_date", ""), "tavily")
            if normalized:
                results.append(normalized)
    return results


async def _serper(ctx: Any, query: str, max_results: int, key: str) -> list[dict[str, Any]]:
    resp = await safe_request(
        ctx, "POST", "https://google.serper.dev/search",
        headers={"X-API-KEY": key, "Content-Type": "application/json"},
        json_body={"q": query, "num": max_results, "gl": "cn", "hl": "zh-cn"},
        timeout=25, max_bytes=2_000_000,
    )
    if resp.status_code >= 400:
        raise SearchError(f"Serper 搜索返回 HTTP {resp.status_code}")
    data = resp.json()
    results = []
    for item in data.get("organic", [])[:max_results]:
        if isinstance(item, dict):
            normalized = _normalize_result(item.get("title", ""), item.get("link", ""), item.get("snippet", ""), item.get("date", ""), "serper")
            if normalized:
                results.append(normalized)
    return results


async def _bocha(ctx: Any, query: str, max_results: int, key: str) -> list[dict[str, Any]]:
    resp = await safe_request(
        ctx, "POST", "https://api.bochaai.com/v1/web-search",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        json_body={"query": query, "count": max_results, "summary": True},
        timeout=25, max_bytes=2_000_000,
    )
    if resp.status_code >= 400:
        raise SearchError(f"博查搜索返回 HTTP {resp.status_code}")
    data = resp.json()
    values = (((data.get("data") or {}).get("webPages") or {}).get("value") or [])[:max_results]
    results = []
    for item in values:
        if isinstance(item, dict):
            snippet = item.get("summary") or item.get("snippet") or ""
            normalized = _normalize_result(item.get("name", ""), item.get("url", ""), snippet, item.get("datePublished", ""), "bocha")
            if normalized:
                results.append(normalized)
    return results


async def _run_provider(ctx: Any, provider: str, query: str, max_results: int) -> list[dict[str, Any]]:
    if provider == "baidu":
        return await _baidu(ctx, query, max_results)
    if provider == "so360":
        return await _so360(ctx, query, max_results)
    if provider == "bing_rss":
        return await _bing_rss(ctx, query, max_results)
    if provider == "tavily":
        key = get_search_key(ctx, "tavily")
        if not key:
            raise SearchError("尚未配置 Tavily API Key")
        return await _tavily(ctx, query, max_results, key)
    if provider == "serper":
        key = get_search_key(ctx, "serper")
        if not key:
            raise SearchError("尚未配置 Serper API Key")
        return await _serper(ctx, query, max_results, key)
    if provider == "bocha":
        key = get_search_key(ctx, "bocha")
        if not key:
            raise SearchError("尚未配置博查 API Key")
        return await _bocha(ctx, query, max_results, key)
    raise SearchError(f"不支持的搜索服务：{provider}")


async def web_search(ctx: Any, query: str, max_results: int = 8) -> dict[str, Any]:
    """Search using the configured provider. No mock fallback: real provider only."""
    provider = load_raw(ctx).get("search", {}).get("provider", "baidu")
    try:
        results = await _run_provider(ctx, provider, query, max_results)
    except SearchError:
        raise
    except URLNotAllowed as exc:
        raise SearchError(f"搜索请求被安全策略拦截：{exc}") from exc
    except httpx.TimeoutException as exc:
        raise SearchError("联网搜索超时，请稍后重试") from exc
    except httpx.HTTPError as exc:
        raise SearchError(f"联网搜索网络错误：{type(exc).__name__}") from exc
    except (ValueError, KeyError) as exc:
        raise SearchError("搜索响应解析失败") from exc
    return {"query": query, "provider": provider, "results": results, "fetched_at": now_iso()}


PROVIDER_LABELS = {"baidu": "百度搜索", "so360": "360 搜索", "bing_rss": "Bing RSS", "tavily": "Tavily", "serper": "Serper", "bocha": "博查"}


async def web_search_with_fallback(ctx: Any, query: str, max_results: int = 8) -> dict[str, Any]:
    configured = load_raw(ctx).get("search", {}).get("provider", "baidu")
    warnings: list[str] = []
    candidates = [configured] + [p for p in ("baidu", "so360", "bing_rss") if p != configured]
    last_error = "未知错误"
    for idx, provider in enumerate(candidates):
        try:
            results = await _run_provider(ctx, provider, query, max_results)
            if not results:
                raise SearchError("未返回结果")
            return {
                "query": query, "provider": provider, "results": results, "fetched_at": now_iso(),
                "fallback": idx > 0, "warnings": warnings,
            }
        except SearchError as exc:
            last_error = str(exc)
            if idx == 0:
                warnings.append(f"{PROVIDER_LABELS.get(provider, provider)}不可用（{exc}），已自动切换备用检索。")
            logger.warning("Search provider %s failed: %s", provider, exc)
            continue
        except (URLNotAllowed, httpx.HTTPError, ValueError) as exc:
            last_error = type(exc).__name__
            logger.warning("Search provider %s error: %s", provider, exc)
            continue
    raise SearchError(f"所有检索服务均不可用（最后错误：{last_error}）")


def dedupe_and_rank(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    unique: list[dict[str, Any]] = []
    for item in results:
        key = item.get("url", "").split("#")[0].rstrip("/")
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    unique.sort(key=lambda r: (r.get("source_tier", 3), 0 if r.get("published") else 1))
    return unique
