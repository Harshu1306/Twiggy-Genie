from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db import get_db
from app.models import User
from app.schemas.auth import (
    AuthResponse,
    EvalTokenRequest,
    EvalTokenResponse,
    LoginRequest,
    ProfileUpdateRequest,
    SignupRequest,
    TokenCreatedOut,
    TokenCreateRequest,
    TokenInfoOut,
    UserProfileOut,
)
from app.services import auth as auth_service

router = APIRouter(tags=["auth"])


@router.post("/api/auth/signup", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def signup_endpoint(payload: SignupRequest, db: Session = Depends(get_db)) -> AuthResponse:
    user, raw_token = auth_service.signup(db, payload)
    return AuthResponse(user=UserProfileOut.model_validate(user), token=raw_token)


@router.post("/api/auth/login", response_model=AuthResponse)
def login_endpoint(payload: LoginRequest, db: Session = Depends(get_db)) -> AuthResponse:
    user, raw_token = auth_service.login(db, payload)
    return AuthResponse(user=UserProfileOut.model_validate(user), token=raw_token)


@router.post("/api/eval/token", response_model=EvalTokenResponse)
def eval_token_endpoint(
    payload: EvalTokenRequest, db: Session = Depends(get_db)
) -> EvalTokenResponse:
    """Exact contract required by BRIEF.md for automated tests."""
    _, raw_token = auth_service.create_eval_user_and_token(db, payload)
    return EvalTokenResponse(token=raw_token)


@router.post(
    "/api/auth/tokens", response_model=TokenCreatedOut, status_code=status.HTTP_201_CREATED
)
def create_token_endpoint(
    payload: TokenCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TokenCreatedOut:
    token_row, raw_token = auth_service.create_user_token(db, current_user, label=payload.label)
    return TokenCreatedOut(
        id=token_row.id,
        label=token_row.label,
        token=raw_token,
        created_at=token_row.created_at,
    )


@router.get("/api/auth/tokens", response_model=list[TokenInfoOut])
def list_tokens_endpoint(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[TokenInfoOut]:
    tokens = auth_service.list_user_tokens(db, current_user)
    return [TokenInfoOut.model_validate(t) for t in tokens]


@router.delete("/api/auth/tokens/{token_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_token_endpoint(
    token_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    auth_service.revoke_user_token(db, current_user, token_id)


@router.get("/api/profile", response_model=UserProfileOut)
def get_profile_endpoint(current_user: User = Depends(get_current_user)) -> UserProfileOut:
    return UserProfileOut.model_validate(current_user)


@router.put("/api/profile", response_model=UserProfileOut)
def update_profile_endpoint(
    payload: ProfileUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserProfileOut:
    updated = auth_service.update_profile(db, current_user, payload)
    return UserProfileOut.model_validate(updated)
