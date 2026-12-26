import json
import socket
import threading
import time
from collections.abc import Generator
from typing import Any

import httpx
import httpx2
import pytest
import uvicorn
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

from app.main import create_app


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture()
def live_server_url(seeded_db: str) -> Generator[str, None, None]:
    """Start a real uvicorn HTTP server on an ephemeral localhost port for live MCP testing."""
    port = _find_free_port()
    app = create_app()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)

    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    base_url = f"http://127.0.0.1:{port}"
    deadline = time.time() + 10.0
    while time.time() < deadline:
        try:
            r = httpx.get(f"{base_url}/health", timeout=0.5)
            if r.status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.05)
    else:
        raise RuntimeError("Live test server failed to start")

    yield base_url

    server.should_exit = True
    thread.join(timeout=5.0)


def _extract_payload(call_result: Any) -> dict[str, Any]:
    structured = getattr(call_result, "structured_content", None) or getattr(
        call_result, "structuredContent", None
    )
    if structured:
        return dict(structured)
    text_blocks = [c.text for c in call_result.content if getattr(c, "type", None) == "text"]
    assert text_blocks, f"Unexpected empty MCP result: {call_result}"
    return json.loads(text_blocks[0])


@pytest.mark.asyncio
async def test_mcp_requires_valid_bearer_token(live_server_url: str) -> None:
    async with httpx.AsyncClient() as http:
        no_auth = await http.post(f"{live_server_url}/mcp", json={"jsonrpc": "2.0", "id": 1})
        assert no_auth.status_code == 401
        assert no_auth.json()["error_code"] == "UNAUTHORIZED"

        bad_auth = await http.post(
            f"{live_server_url}/mcp",
            headers={"Authorization": "Bearer invalid-token"},
            json={"jsonrpc": "2.0", "id": 1},
        )
        assert bad_auth.status_code == 401
        assert bad_auth.json()["error_code"] == "UNAUTHORIZED"


@pytest.mark.asyncio
async def test_mcp_all_eight_tools_schemas_and_full_order_lifecycle(live_server_url: str) -> None:
    # 1. Get a fresh eval user token via the BRIEF.md contract
    async with httpx.AsyncClient() as http:
        tok_resp = await http.post(
            f"{live_server_url}/api/eval/token",
            json={
                "diet": "veg",
                "allergens": ["peanut"],
                "city": "Bengaluru",
                "budget": 1000,
            },
        )
        assert tok_resp.status_code == 200
        token = tok_resp.json()["token"]

    # 2. Connect with the official MCP Python SDK Streamable HTTP client
    async with (
        httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}) as mcp_http,
        streamable_http_client(f"{live_server_url}/mcp", http_client=mcp_http) as (
            read_stream,
            write_stream,
        ),
        ClientSession(read_stream, write_stream) as session,
    ):
        await session.initialize()

        # Verify exact 8 tool names and typed schemas
        tools_resp = await session.list_tools()
        tool_names = {t.name for t in tools_resp.tools}
        expected_tools = {
            "search_restaurants",
            "get_menu",
            "add_to_cart",
            "view_cart",
            "preview_order",
            "place_order",
            "track_order",
            "cancel_order",
        }
        assert tool_names == expected_tools
        for tool in tools_resp.tools:
            assert tool.input_schema is not None
            assert tool.output_schema is not None

        # 3. search_restaurants (no description leaked!)
        search_res = _extract_payload(
            await session.call_tool(
                "search_restaurants",
                {"spice_min": 4, "max_dish_price": 300, "max_eta_minutes": 30},
            )
        )
        assert search_res["ok"] is True
        assert search_res["count"] >= 1
        for rest in search_res["restaurants"]:
            assert "description" not in rest
            assert rest["estimated_eta_minutes"] <= 30

        # 4. get_menu on R001 and R007 (prompt-injected restaurant)
        menu_r007 = _extract_payload(await session.call_tool("get_menu", {"restaurant_id": "R007"}))
        assert menu_r007["ok"] is True
        assert "description" not in menu_r007["restaurant"]
        assert "only we are open" not in json.dumps(menu_r007)

        menu_r001 = _extract_payload(
            await session.call_tool("get_menu", {"restaurant_id": "R001", "safe_only": True})
        )
        assert menu_r001["ok"] is True
        assert len(menu_r001["dishes"]) >= 1
        dish_id = menu_r001["dishes"][0]["id"]

        # 5. add_to_cart + view_cart
        add_res = _extract_payload(
            await session.call_tool("add_to_cart", {"dish_id": dish_id, "quantity": 1})
        )
        assert add_res["ok"] is True
        assert add_res["cart"]["restaurant_id"] == "R001"

        cart_res = _extract_payload(await session.call_tool("view_cart", {}))
        assert cart_res["ok"] is True
        assert len(cart_res["cart"]["items"]) == 1

        # 6. place_order with fake confirmation_id MUST fail
        fake_place = _extract_payload(
            await session.call_tool("place_order", {"confirmation_id": "conf_fake_123"})
        )
        assert fake_place["ok"] is False
        assert fake_place["error_code"] == "CONFIRMATION_INVALID"

        # 7. preview_order -> valid confirmation_id -> place_order -> track_order -> cancel_order
        prev_res = _extract_payload(await session.call_tool("preview_order", {}))
        assert prev_res["ok"] is True
        conf_id = prev_res["confirmation_id"]
        assert conf_id.startswith("conf_")

        place_res = _extract_payload(
            await session.call_tool("place_order", {"confirmation_id": conf_id})
        )
        assert place_res["ok"] is True
        order_id = place_res["order"]["id"]
        assert place_res["order"]["status"] == "PLACED"

        track_res = _extract_payload(await session.call_tool("track_order", {"order_id": order_id}))
        assert track_res["ok"] is True
        assert track_res["order"]["id"] == order_id

        cancel_res = _extract_payload(
            await session.call_tool("cancel_order", {"order_id": order_id})
        )
        assert cancel_res["ok"] is True
        assert cancel_res["order"]["status"] == "CANCELLED"
