"""
Request security for the AutoMorph web server.

- Optional HTTP Basic authentication for the dashboard and API, enabled by
  setting AUTOMORPH_PASSWORD (user name from AUTOMORPH_USERNAME, default "admin").
  The public feed under /repo (F-Droid index, Obtainium export, patched APKs)
  stays reachable without credentials so Obtainium/F-Droid clients keep working.
- Same-origin check for state-changing requests, so other websites open in the
  user's browser cannot trigger runs or change settings (CSRF).
"""

from __future__ import annotations

import base64
import binascii
import logging
import os
import secrets
from typing import Any
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.responses import PlainTextResponse

logger = logging.getLogger("automorph.security")

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
PUBLIC_PREFIX = "/repo"


def is_public_path(path: str) -> bool:
    return path == PUBLIC_PREFIX or path.startswith(PUBLIC_PREFIX + "/")


def is_same_origin(headers: Headers) -> bool:
    """True unless the request clearly comes from another website."""
    fetch_site = headers.get("sec-fetch-site")
    if fetch_site is not None:
        # "none" = typed URL / bookmark, "same-origin" = our own dashboard
        return fetch_site in ("same-origin", "none")

    origin = headers.get("origin")
    if not origin:
        # Non-browser clients (curl, scripts) send neither header
        return True
    if origin == "null":
        return False
    host = headers.get("x-forwarded-host") or headers.get("host") or ""
    return urlsplit(origin).netloc.lower() == host.split(",")[0].strip().lower()


def log_security_startup_warning() -> None:
    """Logs a startup warning when dashboard login is disabled."""
    if not os.getenv("AUTOMORPH_PASSWORD", ""):
        logger.warning(
            "[!] AUTOMORPH_PASSWORD is not set: the dashboard and API are reachable without login. "
            "Set it before exposing AutoMorph beyond a trusted network."
        )


class SecurityMiddleware:
    """Pure ASGI middleware enforcing the CSRF check and optional Basic auth."""

    def __init__(self, app: Any) -> None:
        self.app = app
        self.username = os.getenv("AUTOMORPH_USERNAME", "admin")
        self.password = os.getenv("AUTOMORPH_PASSWORD", "")

    def _authorized(self, headers: Headers) -> bool:
        header = headers.get("authorization", "")
        scheme, _, encoded = header.partition(" ")
        if scheme.lower() != "basic" or not encoded:
            return False
        try:
            decoded = base64.b64decode(encoded.strip(), validate=True).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError):
            return False
        user, sep, password = decoded.partition(":")
        if not sep:
            return False
        user_ok = secrets.compare_digest(user.encode("utf-8"), self.username.encode("utf-8"))
        pass_ok = secrets.compare_digest(password.encode("utf-8"), self.password.encode("utf-8"))
        return user_ok and pass_ok

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        path = scope.get("path", "")

        if scope.get("method", "GET") not in SAFE_METHODS and not is_same_origin(headers):
            response = PlainTextResponse("Cross-site request blocked.", status_code=403)
            await response(scope, receive, send)
            return

        if self.password and not is_public_path(path) and not self._authorized(headers):
            response = PlainTextResponse(
                "Authentication required.",
                status_code=401,
                headers={"WWW-Authenticate": 'Basic realm="AutoMorph", charset="UTF-8"'},
            )
            await response(scope, receive, send)
            return

        await self.app(scope, receive, send)
