"""
FlareSolverr integration for bypassing Cloudflare protection on APKMirror, APKCombo, etc.
Configured via the FLARESOLVERR_URL environment variable (e.g. http://flaresolverr:8191/v1).
Supports routing FlareSolverr through PROXY_URL when both are configured.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

_SESSION_CACHE_LOCK = threading.Lock()
_SESSION_CACHE: dict[str, dict[str, Any]] = {}


def _cache_domain_keys(url: str) -> list[str]:
    """Return normalized hostname keys (exact host + root domain) for session caching."""
    host = (urlparse(url).hostname or "").lower().strip(".")
    if not host:
        return []
    keys = [host]
    parts = host.split(".")
    if len(parts) >= 2:
        root = ".".join(parts[-2:])
        if root not in keys:
            keys.append(root)
    return keys


def _store_session_data(url: str, solution: dict[str, Any]) -> None:
    """Cache solved Cloudflare cookies and User-Agent per domain for downstream downloads."""
    raw_cookies = solution.get("cookies") or []
    cookies: dict[str, str] = {}
    for item in raw_cookies:
        if isinstance(item, dict) and item.get("name") and item.get("value") is not None:
            cookies[str(item["name"])] = str(item["value"])
    user_agent = str(solution.get("userAgent") or "").strip()
    if not cookies and not user_agent:
        return
    entry = {
        "cookies": cookies,
        "user_agent": user_agent,
        "updated_at": time.time(),
    }
    keys = set(_cache_domain_keys(url))
    sol_url = solution.get("url")
    if sol_url:
        keys.update(_cache_domain_keys(str(sol_url)))
    if not keys:
        return
    with _SESSION_CACHE_LOCK:
        for key in keys:
            _SESSION_CACHE[key] = entry


def get_cached_session_data(url: str, max_age: int = 1200) -> tuple[dict[str, str], str | None]:
    """Return cached (cookies, user_agent) solved by FlareSolverr for the URL's host."""
    keys = _cache_domain_keys(url)
    if not keys:
        return {}, None
    now = time.time()
    with _SESSION_CACHE_LOCK:
        for key in keys:
            entry = _SESSION_CACHE.get(key)
            if entry and (now - entry.get("updated_at", 0.0)) < max_age:
                return dict(entry.get("cookies") or {}), (entry.get("user_agent") or None)
    return {}, None


def get_flaresolverr_url() -> str | None:
    """
    Returns normalized FlareSolverr endpoint URL ending in /v1, or None if unset.
    Checks FLARESOLVERR_URL (or FLARESOLVERR).
    """
    raw = (os.getenv("FLARESOLVERR_URL") or os.getenv("FLARESOLVERR") or "").strip()
    if not raw:
        return None
    url = raw.rstrip("/")
    if not url.endswith("/v1"):
        url = f"{url}/v1"
    return url


def is_flaresolverr_enabled() -> bool:
    """Returns True if FLARESOLVERR_URL is configured."""
    return bool(get_flaresolverr_url())


def fetch_via_flaresolverr(
    url: str,
    method: str = "GET",
    post_data: dict | str | None = None,
    timeout: int = 60,
    proxy_url: str | None = None,
) -> str | None:
    """
    Submits a request to FlareSolverr to solve any Cloudflare challenge and retrieve the page HTML.
    If PROXY_URL is configured (or proxy_url passed), FlareSolverr will route its request through the proxy.
    The connection from AutoMorph to FlareSolverr is made directly (bypassing any upstream proxy).
    """
    endpoint = get_flaresolverr_url()
    if not endpoint:
        return None

    try:
        import requests
    except ImportError:
        logger.error("[FlareSolverr] 'requests' library not installed.")
        return None

    # If proxy not explicitly provided, detect active PROXY_URL
    effective_proxy = proxy_url
    if not effective_proxy:
        try:
            import proxy_utils
            effective_proxy = proxy_utils.get_proxy()
        except Exception:
            effective_proxy = os.getenv("PROXY_URL") or os.getenv("PROXY")

    cmd = "request.post" if method.upper() == "POST" else "request.get"
    payload: dict[str, Any] = {
        "cmd": cmd,
        "url": url,
        "maxTimeout": max(15000, timeout * 1000),
    }

    if method.upper() == "POST" and post_data is not None:
        if isinstance(post_data, dict):
            import urllib.parse
            payload["postData"] = urllib.parse.urlencode(post_data)
        else:
            payload["postData"] = str(post_data)

    if effective_proxy:
        payload["proxy"] = {"url": effective_proxy}

    def _execute_flaresolverr(req_payload: dict[str, Any]) -> str | None:
        with requests.Session() as session:
            # AutoMorph connects to FlareSolverr directly (never through upstream proxy)
            session.trust_env = False
            resp = session.post(
                endpoint,
                json=req_payload,
                headers={"Content-Type": "application/json"},
                timeout=timeout + 15,
            )
            resp.raise_for_status()
            data = resp.json()

        if data.get("status") == "ok":
            solution = data.get("solution", {})
            html = solution.get("response", "")
            status_code = solution.get("status", 200)
            if status_code in (200, 201) and html and len(html) > 100:
                _store_session_data(url, solution)
                logger.info(f"  [FlareSolverr] Solved Cloudflare challenge for: {url}")
                return html
            else:
                logger.warning(
                    f"  [FlareSolverr] Solved with status {status_code} for {url} (response length {len(html)})"
                )
        else:
            logger.warning(f"  [FlareSolverr] Response status not ok for {url}: {data.get('message')}")
        return None

    try:
        html = _execute_flaresolverr(payload)
        if html:
            return html
        # If FlareSolverr failed while using a proxy, retry once without proxy through FlareSolverr
        if effective_proxy and "proxy" in payload:
            logger.info(f"  [FlareSolverr] Retrying {url} directly without proxy through FlareSolverr...")
            no_proxy_payload = dict(payload)
            no_proxy_payload.pop("proxy", None)
            return _execute_flaresolverr(no_proxy_payload)
    except Exception as e:
        logger.warning(f"  [FlareSolverr] Failed connecting to FlareSolverr at {endpoint} for {url}: {e}")
        # Retry without proxy if proxy caused connection failure
        if effective_proxy and "proxy" in payload:
            try:
                logger.info(f"  [FlareSolverr] Retrying {url} directly without proxy through FlareSolverr...")
                no_proxy_payload = dict(payload)
                no_proxy_payload.pop("proxy", None)
                return _execute_flaresolverr(no_proxy_payload)
            except Exception as e2:
                logger.warning(f"  [FlareSolverr] Direct retry also failed: {e2}")

    return None
