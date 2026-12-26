from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.agent.genie import (
    create_chat_session,
    run_edited_genie_turn_sse,
    run_genie_turn_sse,
)
from app.api.deps import extract_bearer_token, get_current_user
from app.config import get_settings
from app.db import get_db
from app.models import ChatMessage, ChatSession, User
from app.schemas.chat import (
    ChatMessageOut,
    ChatSendMessageRequest,
    ChatSessionCreateRequest,
    ChatSessionDetailOut,
    ChatSessionOut,
)
from app.services.errors import ServiceError

router = APIRouter(tags=["chat"])


def _resolve_self_mcp_url(request: Request) -> str:
    host = (request.url.hostname or "").lower()
    if host in ("127.0.0.1", "localhost"):
        port = request.url.port or 8000
        return f"http://127.0.0.1:{port}/mcp"

    configured = get_settings().backend_base_url.strip().rstrip("/")
    if configured and not any(
        configured.startswith(prefix)
        for prefix in ("http://127.0.0.1", "http://localhost", "https://127.0.0.1")
    ):
        return f"{configured}/mcp"

    # On Vercel / reverse-proxied hosts, derive our public origin from forwarded headers.
    fwd_proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "https").split(
        ","
    )[0].strip()
    fwd_host = (
        request.headers.get("x-forwarded-host")
        or request.headers.get("host")
        or request.url.netloc
    ).split(",")[0].strip()
    if fwd_host:
        return f"{fwd_proto}://{fwd_host}/mcp"
    return f"{configured}/mcp"


@router.post(
    "/api/chat/sessions",
    response_model=ChatSessionOut,
    status_code=status.HTTP_201_CREATED,
)
def create_session_endpoint(
    payload: ChatSessionCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChatSessionOut:
    cs = create_chat_session(db, current_user, title=payload.title)
    return ChatSessionOut.model_validate(cs)


@router.get("/api/chat/sessions", response_model=list[ChatSessionOut])
def list_sessions_endpoint(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ChatSessionOut]:
    rows = list(
        db.scalars(
            select(ChatSession)
            .where(ChatSession.user_id == current_user.id)
            .order_by(ChatSession.updated_at.desc())
            .limit(30)
        ).all()
    )
    return [ChatSessionOut.model_validate(r) for r in rows]


@router.get("/api/chat/sessions/{session_id}", response_model=ChatSessionDetailOut)
def get_session_endpoint(
    session_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChatSessionDetailOut:
    cs = db.scalar(
        select(ChatSession)
        .options(selectinload(ChatSession.messages))
        .where(ChatSession.id == session_id, ChatSession.user_id == current_user.id)
    )
    if cs is None:
        raise ServiceError("SESSION_NOT_FOUND", "Chat session not found.", 404)
    return ChatSessionDetailOut(
        id=cs.id,
        title=cs.title,
        pending_confirmation_id=cs.pending_confirmation_id,
        pending_confirmation_step=cs.pending_confirmation_step,
        pending_budget_override_needed=cs.pending_budget_override_needed,
        created_at=cs.created_at,
        updated_at=cs.updated_at,
        messages=[ChatMessageOut.model_validate(m) for m in cs.messages],
    )


@router.post("/api/chat/sessions/{session_id}/messages")
async def send_message_sse_endpoint(
    session_id: UUID,
    payload: ChatSendMessageRequest,
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    cs = db.scalar(
        select(ChatSession).where(
            ChatSession.id == session_id, ChatSession.user_id == current_user.id
        )
    )
    if cs is None:
        raise ServiceError("SESSION_NOT_FOUND", "Chat session not found.", 404)

    raw_token = extract_bearer_token(authorization)
    mcp_url = _resolve_self_mcp_url(request)

    return StreamingResponse(
        run_genie_turn_sse(
            session_id=session_id,
            user_id=current_user.id,
            user_text=payload.content,
            bearer_token=raw_token,
            mcp_url=mcp_url,
            is_retry=payload.is_retry,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/api/chat/sessions/{session_id}/messages/{message_id}/edit")
async def edit_message_sse_endpoint(
    session_id: UUID,
    message_id: UUID,
    payload: ChatSendMessageRequest,
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """Edit an earlier user message: rewind later history, invalidate pending confirmations, re-run."""
    cs = db.scalar(
        select(ChatSession).where(
            ChatSession.id == session_id, ChatSession.user_id == current_user.id
        )
    )
    if cs is None:
        raise ServiceError("SESSION_NOT_FOUND", "Chat session not found.", 404)

    target = db.scalar(
        select(ChatMessage).where(
            ChatMessage.id == message_id, ChatMessage.session_id == session_id
        )
    )
    if target is None:
        raise ServiceError("MESSAGE_NOT_FOUND", "Chat message not found.", 404)
    if target.role != "user":
        raise ServiceError("INVALID_EDIT_TARGET", "Only user messages can be edited.", 400)

    raw_token = extract_bearer_token(authorization)
    mcp_url = _resolve_self_mcp_url(request)

    return StreamingResponse(
        run_edited_genie_turn_sse(
            session_id=session_id,
            message_id=message_id,
            user_id=current_user.id,
            new_text=payload.content,
            bearer_token=raw_token,
            mcp_url=mcp_url,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
