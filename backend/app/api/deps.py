from typing import Annotated

from fastapi import Depends, Header
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.services import auth as auth_service
from app.services.errors import ServiceError


def extract_bearer_token(authorization: str | None) -> str:
    if not authorization:
        raise ServiceError("UNAUTHORIZED", "Missing Authorization header.", 401)
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise ServiceError(
            "UNAUTHORIZED", "Authorization header must use Bearer <token>.", 401
        )
    return token.strip()


def get_current_user(
    authorization: Annotated[str | None, Header()] = None,
    db: Session = Depends(get_db),
) -> User:
    raw_token = extract_bearer_token(authorization)
    return auth_service.authenticate_bearer_token(db, raw_token)
