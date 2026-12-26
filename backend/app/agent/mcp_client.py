from __future__ import annotations

import json
from contextlib import AsyncExitStack
from types import TracebackType
from typing import Any, Self

import httpx2
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client


class TwiggyMCPClient:
    """Real MCP Streamable HTTP client connecting Genie to our own /mcp endpoint."""

    def __init__(self, mcp_url: str, bearer_token: str) -> None:
        self.mcp_url = mcp_url
        self.bearer_token = bearer_token
        self._stack = AsyncExitStack()
        self._session: ClientSession | None = None

    async def __aenter__(self) -> Self:
        http_client = await self._stack.enter_async_context(
            httpx2.AsyncClient(
                headers={"Authorization": f"Bearer {self.bearer_token}"},
                timeout=30.0,
            )
        )
        read_stream, write_stream = await self._stack.enter_async_context(
            streamable_http_client(self.mcp_url, http_client=http_client)
        )
        self._session = await self._stack.enter_async_context(
            ClientSession(read_stream, write_stream)
        )
        await self._session.initialize()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self._stack.aclose()
        self._session = None

    async def list_tools(self) -> list[dict[str, Any]]:
        assert self._session is not None
        resp = await self._session.list_tools()
        return [
            {
                "name": tool.name,
                "description": tool.description or "",
                "input_schema": tool.input_schema or {"type": "object", "properties": {}},
            }
            for tool in resp.tools
        ]

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        assert self._session is not None
        # Strip None values so Pydantic defaults apply cleanly over JSON-RPC.
        clean_args = {k: v for k, v in arguments.items() if v is not None}
        result = await self._session.call_tool(name, clean_args)
        structured = getattr(result, "structured_content", None) or getattr(
            result, "structuredContent", None
        )
        if structured:
            return dict(structured)
        texts = [c.text for c in result.content if getattr(c, "type", None) == "text"]
        if not texts:
            return {"ok": False, "error_code": "EMPTY_TOOL_RESPONSE", "message": "Empty response"}
        try:
            return json.loads(texts[0])
        except json.JSONDecodeError:
            return {"ok": False, "error_code": "MCP_TOOL_ERROR", "message": texts[0]}
