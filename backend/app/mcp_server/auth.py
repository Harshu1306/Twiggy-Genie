from __future__ import annotations

import contextvars
import uuid
from typing import Any

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.api.deps import extract_bearer_token
from app.db import get_session_factory
from app.services import auth as auth_service
from app.services.errors import ServiceError

current_mcp_user_id: contextvars.ContextVar[uuid.UUID | None] = contextvars.ContextVar(
    "current_mcp_user_id", default=None
)


class MCPBearerAuthASGI:
    """ASGI wrapper authenticating every /mcp HTTP request via per-user Bearer token."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # Allow CORS preflight to pass cleanly.
        if scope.get("method", "").upper() == "OPTIONS":
            await self.app(scope, receive, send)
            return

        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        auth_header = headers.get("authorization")

        try:
            raw_token = extract_bearer_token(auth_header)
            with get_session_factory()() as db:
                user = auth_service.authenticate_bearer_token(db, raw_token)
                user_id = user.id
        except ServiceError as exc:
            response = JSONResponse(
                status_code=exc.http_status,
                content={
                    "ok": False,
                    "error_code": exc.code,
                    "message": exc.message,
                },
                headers={"WWW-Authenticate": 'Bearer realm="twiggy-mcp"'},
            )
            await response(scope, receive, send)
            return

        ctx_token = current_mcp_user_id.set(user_id)
        try:
            # Normalize /mcp/ -> /mcp so inner Starlette route matches both with zero 307 redirects.
            path: str = scope.get("path", "")
            if path == "/mcp/":
                new_scope: dict[str, Any] = dict(scope)
                new_scope["path"] = "/mcp"
                await self.app(new_scope, receive, send)
            else:
                await self.app(scope, receive, send)
        finally:
            current_mcp_user_id.reset(ctx_token)
