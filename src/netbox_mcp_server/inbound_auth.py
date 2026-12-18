"""Inbound bearer-token auth for the MCP HTTP surface.

Clients (n8n, agent fabric) must present `Authorization: Bearer <token>` on
every request except `/health`, which stays open so liveness probes don't
need to hold the secret.

This file is Swyft-specific scaffolding on top of the upstream
`netbox-mcp-server`; the upstream source files are intentionally untouched
so future merges from netboxlabs/netbox-mcp-server stay clean.
"""
from __future__ import annotations

import hmac
import logging

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp

logger = logging.getLogger("netbox.inbound_auth")

OPEN_PATHS: frozenset[str] = frozenset({"/health"})


class BearerTokenMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp, expected_token: str) -> None:
        super().__init__(app)
        if not expected_token:
            raise ValueError("BearerTokenMiddleware requires a non-empty token")
        self._expected = expected_token

    async def dispatch(self, request: Request, call_next):
        if request.url.path in OPEN_PATHS:
            return await call_next(request)

        header = request.headers.get("authorization", "")
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer" or not token or not hmac.compare_digest(
            token, self._expected
        ):
            # Put diagnostics in the message itself — the upstream's plain-
            # text log formatter doesn't surface `extra` fields, and seeing
            # path/method/client is the difference between a 30-second debug
            # session and a 30-minute one.
            client_host = request.client.host if request.client else "-"
            logger.warning(
                "inbound_auth_rejected path=%s method=%s client=%s has_header=%s scheme=%s",
                request.url.path,
                request.method,
                client_host,
                bool(header),
                scheme.lower() if scheme else "-",
            )
            return JSONResponse({"error": "unauthorized"}, status_code=401)

        return await call_next(request)
