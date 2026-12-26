from typing import Any


class ServiceError(Exception):
    """Domain error raised by the shared service layer and translated by REST and MCP."""

    def __init__(
        self,
        code: str,
        message: str,
        http_status: int = 400,
        extra: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status
        self.extra = extra or {}
