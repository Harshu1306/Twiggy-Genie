import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from starlette.routing import Route

from app.api.auth import router as auth_router
from app.api.cart import router as cart_router
from app.api.catalog import router as catalog_router
from app.api.chat import router as chat_router
from app.api.orders import router as orders_router
from app.config import get_settings
from app.db import dispose_engine, get_engine
from app.mcp_server.server import create_mcp_server
from app.services.errors import ServiceError


def _configure_logging() -> None:
    logger = logging.getLogger("twiggy")
    logger.setLevel(logging.INFO)
    if not logger.handlers and not logging.getLogger().handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s")
        )
        logger.addHandler(handler)


def create_app() -> FastAPI:
    _configure_logging()
    settings = get_settings()
    mcp_server, authed_mcp_asgi = create_mcp_server()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        try:
            async with mcp_server.session_manager.run():
                yield
        finally:
            dispose_engine()

    app = FastAPI(
        title="Twiggy Genie Commerce & MCP Backend",
        version="0.1.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Mcp-Session-Id", "MCP-Protocol-Version"],
    )

    @app.exception_handler(ServiceError)
    async def service_error_handler(_request: Request, exc: ServiceError) -> JSONResponse:
        body = {
            "ok": False,
            "error_code": exc.code,
            "message": exc.message,
            **exc.extra,
        }
        return JSONResponse(status_code=exc.http_status, content=body)

    @app.get("/health")
    def health() -> dict[str, str]:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"status": "ok", "db": "connected"}

    app.include_router(auth_router)
    app.include_router(catalog_router)
    app.include_router(cart_router)
    app.include_router(orders_router)
    app.include_router(chat_router)

    # Mount Streamable HTTP MCP at /mcp (and /mcp/) with zero 307 redirects.
    app.router.routes.append(
        Route("/mcp", endpoint=authed_mcp_asgi, methods=["GET", "POST", "DELETE", "OPTIONS"])
    )
    app.router.routes.append(
        Route("/mcp/", endpoint=authed_mcp_asgi, methods=["GET", "POST", "DELETE", "OPTIONS"])
    )

    return app


app = create_app()
