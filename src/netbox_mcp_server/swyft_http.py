"""Swyft-specific HTTP launcher for netbox-mcp-server.

The upstream `server.py` exposes a `FastMCP` instance and hands transport
off to `mcp.run(transport=...)`, which hides the underlying Starlette app.
For deployment behind n8n we need:

1. Inbound bearer-token middleware on every request except /health.
2. A `/health` route for the Docker HEALTHCHECK.
3. A predictable uvicorn launch (no stdio fork) on a port we control.

Rather than modifying upstream files, this module imports the upstream
``mcp`` instance, wraps the FastMCP-generated Starlette app, and exposes
``get_app()`` so uvicorn can drive it via `--factory`.
"""
from __future__ import annotations

import logging
import os
import sys

from starlette.responses import JSONResponse
from starlette.routing import Route

from . import server as server_module
from .config import Settings
from .inbound_auth import BearerTokenMiddleware
from .netbox_client import NetBoxRestClient
from .server import mcp  # upstream FastMCP instance — DO NOT REASSIGN

logger = logging.getLogger("netbox.swyft_http")


async def _health(_request):
    return JSONResponse({"status": "ok"})


def _init_netbox_client() -> None:
    """Initialize the upstream NetBox client.

    `server.py` does this inside its own `main()` entrypoint (stdio/HTTP
    transports it owns). The uvicorn `--factory get_app` path bypasses
    that `main()`, so the module-level `netbox` global stays `None` and
    every tool call hits `NoneType.get(...)`. We replicate the init here.
    """
    if server_module.netbox is not None:
        return
    settings = Settings()
    server_module.netbox = NetBoxRestClient(
        url=str(settings.netbox_url),
        token=settings.netbox_token.get_secret_value(),
        verify_ssl=settings.verify_ssl,
    )
    logger.info("netbox client initialized (url=%s)", settings.netbox_url)


def get_app():
    """Factory for uvicorn `--factory netbox_mcp_server.swyft_http:get_app`."""
    token = os.environ.get("NETBOX_MCP_BEARER_TOKEN", "")
    if not token:
        sys.exit(
            "NETBOX_MCP_BEARER_TOKEN is required. Set it in .env (or pass via "
            "the environment) before starting netbox-mcp."
        )

    _init_netbox_client()

    # FastMCP v3 (jlowin) exposes the ASGI app via http_app().
    app = mcp.http_app()
    app.add_middleware(BearerTokenMiddleware, expected_token=token)
    app.routes.append(Route("/health", _health, methods=["GET"]))
    return app


def main():
    import uvicorn

    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "3012"))
    logger.info("netbox_mcp_starting bind=%s:%s", host, port)
    # Don't suppress uvicorn's default log_config — we want its per-request
    # access log to see what clients (n8n, etc.) are actually hitting.
    uvicorn.run(get_app(), host=host, port=port)


if __name__ == "__main__":
    main()
