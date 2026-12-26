from __future__ import annotations

from starlette.requests import Request

from app.api.chat import _resolve_self_mcp_url
from app.config import Settings, get_settings
from app.db import build_engine, is_serverless_or_pooled_postgres


def _make_request(
    *,
    scheme: str = "https",
    host: str = "twiggy-api.vercel.app",
    port: int = 443,
    headers: list[tuple[bytes, bytes]] | None = None,
) -> Request:
    scope = {
        "type": "http",
        "method": "POST",
        "scheme": scheme,
        "server": (host, port),
        "path": "/api/chat/sessions/test/messages",
        "query_string": b"",
        "headers": headers or [(b"host", host.encode("latin-1"))],
    }
    return Request(scope)


def test_neon_pooler_and_vercel_enable_nullpool_and_disable_prepared_statements(
    monkeypatch,
) -> None:
    pooled_url = (
        "postgresql://user:pass@ep-cool-123-pooler.ap-southeast-1.aws.neon.tech/"
        "neondb?sslmode=require"
    )
    direct_url = (
        "postgresql://user:pass@ep-cool-123.ap-southeast-1.aws.neon.tech/"
        "neondb?sslmode=require"
    )

    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.delenv("AWS_LAMBDA_FUNCTION_NAME", raising=False)
    assert is_serverless_or_pooled_postgres("sqlite:///./test.db") is False
    assert is_serverless_or_pooled_postgres(pooled_url) is True
    assert is_serverless_or_pooled_postgres(direct_url) is False

    engine = build_engine(pooled_url)
    try:
        assert engine.pool.__class__.__name__ == "NullPool"
    finally:
        engine.dispose()

    monkeypatch.setenv("VERCEL", "1")
    assert is_serverless_or_pooled_postgres(direct_url) is True

    s = Settings(database_url=pooled_url, direct_database_url=direct_url)
    assert s.normalized_database_url.startswith("postgresql+psycopg://")
    assert "-pooler." in s.normalized_database_url
    assert s.normalized_direct_database_url.startswith("postgresql+psycopg://")
    assert "-pooler." not in s.normalized_direct_database_url


def test_resolve_self_mcp_url_handles_localhost_vercel_headers_and_explicit_base(
    monkeypatch,
) -> None:
    local_req = _make_request(
        scheme="http",
        host="127.0.0.1",
        port=8000,
        headers=[(b"host", b"127.0.0.1:8000")],
    )
    assert _resolve_self_mcp_url(local_req) == "http://127.0.0.1:8000/mcp"

    # When BACKEND_BASE_URL is still local default on Vercel, derive from forwarded headers
    monkeypatch.setenv("BACKEND_BASE_URL", "http://127.0.0.1:8000")
    get_settings.cache_clear()
    try:
        vercel_req = _make_request(
            scheme="http",
            host="internal",
            port=80,
            headers=[
                (b"x-forwarded-proto", b"https"),
                (b"x-forwarded-host", b"twiggy-api.vercel.app"),
            ],
        )
        assert _resolve_self_mcp_url(vercel_req) == "https://twiggy-api.vercel.app/mcp"

        # When BACKEND_BASE_URL is explicitly configured, prefer it
        monkeypatch.setenv("BACKEND_BASE_URL", "https://api.twiggy.example")
        get_settings.cache_clear()
        assert _resolve_self_mcp_url(vercel_req) == "https://api.twiggy.example/mcp"
    finally:
        monkeypatch.delenv("BACKEND_BASE_URL", raising=False)
        get_settings.cache_clear()
