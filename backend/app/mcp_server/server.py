from __future__ import annotations

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.types import ASGIApp

from app.mcp_server.auth import MCPBearerAuthASGI
from app.mcp_server.tools import register_tools


def create_mcp_server() -> tuple[MCPServer, ASGIApp]:
    """Create the official MCP Python SDK Streamable HTTP server wrapped in Bearer auth."""
    mcp = MCPServer(
        name="Twiggy Genie MCP",
        instructions=(
            "Twiggy food delivery commerce tools. Always respect the user's diet, allergens, "
            "and budget. Always call preview_order and get explicit user confirmation before "
            "calling place_order."
        ),
    )
    register_tools(mcp)

    # Stateless Streamable HTTP avoids session-affinity issues across restarts/deployments
    # while supporting Claude Desktop, Cursor, MCP Inspector, and automated clients cleanly.
    starlette_mcp_app = mcp.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    authed_asgi = MCPBearerAuthASGI(starlette_mcp_app)
    return mcp, authed_asgi
