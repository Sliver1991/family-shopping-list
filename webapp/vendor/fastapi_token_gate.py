"""Lightweight FastAPI HTTP/WebSocket URL-token gate with 404 bot masking and local bypass.

Exports: DEFAULT_COOKIE_NAME, DEFAULT_COOKIE_MAX_AGE, is_direct_local_request,
has_valid_token_cookie, is_websocket_authorized, install_token_gate.
Inputs: FastAPI app, secret access_token, optional cookie_name, path_prefix, max_age, allow_local_bypass.
Returns: Installs middleware in place; auth helpers return bool.
"""

from __future__ import annotations

import re
import secrets
from typing import Mapping

from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import PlainTextResponse, RedirectResponse

DEFAULT_COOKIE_NAME = "access_token"
DEFAULT_COOKIE_MAX_AGE = 30 * 86400
_LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "[::1]"})
_PROXY_HEADERS = ("cf-connecting-ip", "cf-ray", "x-forwarded-for")


def _extract_hostname(host_header: str) -> str:
    raw = (host_header or "").strip().lower()
    if raw.startswith("["):
        end = raw.find("]")
        return raw[: end + 1] if end != -1 else raw
    return raw.split(":", 1)[0]


def is_direct_local_request(headers: Mapping[str, str], client_host: str) -> bool:
    """Return True only for unproxied localhost requests (never tunneled/proxied traffic)."""
    if client_host not in ("127.0.0.1", "::1"):
        return False
    lower_headers = {k.lower(): v for k, v in headers.items()}
    for hdr in _PROXY_HEADERS:
        if lower_headers.get(hdr):
            return False
    hostname = _extract_hostname(lower_headers.get("host", ""))
    return hostname in _LOCAL_HOSTS


def has_valid_token_cookie(
    cookies: Mapping[str, str],
    expected_token: str,
    *,
    cookie_name: str = DEFAULT_COOKIE_NAME,
) -> bool:
    """Constant-time check for a matching token cookie."""
    cookie_val = cookies.get(cookie_name, "")
    return bool(cookie_val) and secrets.compare_digest(cookie_val, expected_token)


def is_websocket_authorized(
    ws: WebSocket,
    expected_token: str | None,
    *,
    cookie_name: str = DEFAULT_COOKIE_NAME,
    allow_local_bypass: bool = True,
) -> bool:
    """Return True if a WebSocket connection passes the token gate (or gating is disabled)."""
    token = (expected_token or "").strip()
    if not token:
        return True
    if has_valid_token_cookie(ws.cookies, token, cookie_name=cookie_name):
        return True
    if allow_local_bypass:
        client_host = ws.client.host if ws.client else ""
        if is_direct_local_request(ws.headers, client_host):
            return True
    return False


def install_token_gate(
    app: FastAPI,
    access_token: str | None,
    *,
    cookie_name: str = DEFAULT_COOKIE_NAME,
    path_prefix: str = "/k",
    max_age: int = DEFAULT_COOKIE_MAX_AGE,
    allow_local_bypass: bool = True,
) -> None:
    """Install HTTP middleware requiring `<path_prefix>/<token>` entry or a valid cookie.

    Unauthenticated requests receive `404 Not Found` to hide the app from scanning bots.
    No-op when `access_token` is empty or None.
    """
    expected = (access_token or "").strip()
    if not expected:
        return

    norm_prefix = "/" + path_prefix.strip("/")
    token_path_re = re.compile(rf"^{re.escape(norm_prefix)}/([^/]+)/?$")

    @app.middleware("http")
    async def _token_gate_middleware(request: Request, call_next):
        match = token_path_re.match(request.url.path)
        if match is not None:
            candidate = match.group(1)
            if secrets.compare_digest(candidate, expected):
                is_https = (
                    request.url.scheme == "https"
                    or request.headers.get("x-forwarded-proto", "").lower() == "https"
                )
                resp = RedirectResponse(
                    url="/",
                    status_code=302,
                    headers={"Cache-Control": "no-store"},
                )
                resp.set_cookie(
                    cookie_name,
                    expected,
                    max_age=max_age,
                    httponly=True,
                    samesite="lax",
                    secure=is_https,
                    path="/",
                )
                return resp
            return PlainTextResponse("Not Found", status_code=404)

        if has_valid_token_cookie(request.cookies, expected, cookie_name=cookie_name):
            return await call_next(request)
        if allow_local_bypass:
            client_host = request.client.host if request.client else ""
            if is_direct_local_request(request.headers, client_host):
                return await call_next(request)
        return PlainTextResponse("Not Found", status_code=404)
