"""Outbound HTTP with SSRF protection.

Every server-side request to a configurable URL goes through ``safe_request``:
scheme must be http/https, credentials in URL are rejected, and the hostname is
resolved and checked so that loopback, private, link-local, reserved, multicast
and unspecified addresses are refused (including on redirects).
"""
from __future__ import annotations

import ipaddress
import socket
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx

REDIRECT_STATUSES = {301, 302, 303, 307, 308}
BLOCKED_HOST_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home.arpa")


class URLNotAllowed(ValueError):
    """Raised when a URL fails the outbound request policy."""


def _normalize_host(hostname: str) -> str:
    host = hostname.strip().rstrip(".").lower()
    if not host:
        raise URLNotAllowed("URL 缺少主机名")
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise URLNotAllowed("主机名格式无效") from exc
    return host


def _assert_public_ip(raw_ip: str) -> None:
    try:
        ip = ipaddress.ip_address(raw_ip.split("%")[0])
    except ValueError as exc:
        raise URLNotAllowed(f"无法识别的 IP 地址：{raw_ip}") from exc
    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or not ip.is_global
    ):
        raise URLNotAllowed(f"已拒绝访问非公网地址：{ip}")


def validate_public_url(url: str, *, resolve: bool = True) -> str:
    if not isinstance(url, str) or not url.strip():
        raise URLNotAllowed("URL 不能为空")
    try:
        parts = urlsplit(url.strip())
    except ValueError as exc:
        raise URLNotAllowed("URL 格式无效") from exc
    if parts.scheme.lower() not in {"http", "https"}:
        raise URLNotAllowed("仅允许 http/https 协议")
    if parts.username or parts.password:
        raise URLNotAllowed("URL 中不允许包含用户名或密码")
    if not parts.hostname:
        raise URLNotAllowed("URL 缺少主机名")
    try:
        _ = parts.port
    except ValueError as exc:
        raise URLNotAllowed("URL 端口无效") from exc
    host = _normalize_host(parts.hostname)
    if host == "localhost" or host.endswith(BLOCKED_HOST_SUFFIXES):
        raise URLNotAllowed("已拒绝访问本机或内网主机")
    if host in {"metadata", "metadata.google.internal", "instance-data"}:
        raise URLNotAllowed("已拒绝访问云元数据地址")

    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        _assert_public_ip(str(literal))
        return url.strip()

    if resolve:
        port = parts.port or (443 if parts.scheme.lower() == "https" else 80)
        try:
            infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except socket.gaierror as exc:
            raise URLNotAllowed(f"域名解析失败：{host}") from exc
        if not infos:
            raise URLNotAllowed(f"域名解析失败：{host}")
        for info in infos:
            sockaddr = info[4]
            _assert_public_ip(str(sockaddr[0]))
    return url.strip()


async def safe_request(
    ctx: Any,
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    params: dict[str, Any] | None = None,
    json_body: Any = None,
    data: Any = None,
    timeout: float = 20.0,
    max_bytes: int = 3_000_000,
    max_redirects: int = 3,
    follow_redirects: bool = True,
) -> httpx.Response:
    """Perform an HTTP request after validating every hop against SSRF policy."""
    method = method.upper()
    current_url = validate_public_url(url)
    current_method = method
    current_json = json_body
    current_data = data

    transport = getattr(ctx, "http_transport", None)
    client_kwargs: dict[str, Any] = {"follow_redirects": False, "timeout": timeout}
    if transport is not None:
        client_kwargs["transport"] = transport

    async with httpx.AsyncClient(**client_kwargs) as client:
        for hop in range(max_redirects + 1):
            request = client.build_request(
                current_method,
                current_url,
                headers=headers,
                params=params if hop == 0 else None,
                json=current_json,
                data=current_data,
            )
            response = await client.send(request, stream=True)
            try:
                chunks: list[bytes] = []
                total = 0
                async for chunk in response.aiter_bytes():
                    total += len(chunk)
                    if total > max_bytes:
                        raise ValueError("响应体积超过上限")
                    chunks.append(chunk)
                # ``aiter_bytes`` returns decoded bytes; drop framing headers so callers
                # (e.g. httpx.Response.json) do not try to decompress a second time.
                clean_headers = [
                    (k, v) for k, v in response.headers.multi_items()
                    if k.lower() not in ("content-encoding", "content-length", "transfer-encoding")
                ]
                built = httpx.Response(
                    status_code=response.status_code,
                    headers=httpx.Headers(clean_headers),
                    content=b"".join(chunks),
                    request=request,
                )
                location = response.headers.get("location")
                if response.status_code in REDIRECT_STATUSES and location:
                    if not follow_redirects:
                        return built
                    if hop >= max_redirects:
                        raise URLNotAllowed("重定向次数过多")
                    current_url = validate_public_url(urljoin(current_url, location))
                    if response.status_code == 303 or (
                        response.status_code in (301, 302) and current_method == "POST"
                    ):
                        current_method = "GET"
                        current_json = None
                        current_data = None
                    continue
                return built
            finally:
                await response.aclose()
    raise URLNotAllowed("请求未完成")
