from __future__ import annotations

import hashlib
import secrets
import uuid

from pwdlib import PasswordHash
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ApiToken, User, utcnow
from app.schemas.auth import (
    EvalTokenRequest,
    LoginRequest,
    ProfileUpdateRequest,
    SignupRequest,
)
from app.services.errors import ServiceError
from app.services.geo import default_city_address, get_city_coords, normalize_city
from app.services.guardrails import canonicalize_allergens

password_hasher = PasswordHash.recommended()


def hash_password(password: str) -> str:
    return password_hasher.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    return password_hasher.verify(password, hashed)


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def issue_api_token(session: Session, user: User, label: str = "default") -> tuple[ApiToken, str]:
    raw_token = f"twg_{secrets.token_urlsafe(32)}"
    token_row = ApiToken(
        user_id=user.id,
        token_hash=hash_token(raw_token),
        label=label,
    )
    session.add(token_row)
    session.flush()
    return token_row, raw_token


def signup(session: Session, req: SignupRequest) -> tuple[User, str]:
    email_norm = req.email.strip().lower()
    existing = session.scalar(select(User).where(User.email == email_norm))
    if existing is not None:
        raise ServiceError(
            "EMAIL_EXISTS",
            "An account with this email already exists. Try logging in instead.",
            409,
        )

    city = normalize_city(req.city)
    default_lat, default_lng = get_city_coords(city)
    lat = req.lat if req.lat is not None else default_lat
    lng = req.lng if req.lng is not None else default_lng
    address = req.address.strip() if req.address and req.address.strip() else default_city_address(
        city
    )

    user = User(
        email=email_norm,
        password_hash=hash_password(req.password),
        name=req.name.strip(),
        address=address,
        city=city,
        lat=lat,
        lng=lng,
        diet=req.diet,
        allergens=canonicalize_allergens(req.allergens),
        default_budget=req.default_budget,
        profile_version=1,
        is_eval=False,
    )
    session.add(user)
    session.flush()
    _, raw_token = issue_api_token(session, user, label="session")
    session.commit()
    session.refresh(user)
    return user, raw_token


def login(session: Session, req: LoginRequest) -> tuple[User, str]:
    email_norm = req.email.strip().lower()
    user = session.scalar(select(User).where(User.email == email_norm))
    if user is None or not verify_password(req.password, user.password_hash):
        raise ServiceError("INVALID_CREDENTIALS", "Incorrect email or password", 401)

    _, raw_token = issue_api_token(session, user, label="session")
    session.commit()
    return user, raw_token


def create_eval_user_and_token(session: Session, req: EvalTokenRequest) -> tuple[User, str]:
    """POST /api/eval/token implementation matching BRIEF.md exactly."""
    city = normalize_city(req.city)
    lat, lng = get_city_coords(city)
    uid = uuid.uuid4()
    user = User(
        id=uid,
        email=f"eval_{uid.hex}@twiggy.local",
        password_hash=hash_password(secrets.token_urlsafe(24)),
        name=f"Eval User ({city})",
        address=default_city_address(city),
        city=city,
        lat=lat,
        lng=lng,
        diet=req.diet,
        allergens=canonicalize_allergens(req.allergens),
        default_budget=req.budget,
        profile_version=1,
        is_eval=True,
    )
    session.add(user)
    session.flush()
    _, raw_token = issue_api_token(session, user, label="eval")
    session.commit()
    session.refresh(user)
    return user, raw_token


def authenticate_bearer_token(session: Session, raw_token: str) -> User:
    if not raw_token or not raw_token.strip():
        raise ServiceError("UNAUTHORIZED", "Missing bearer token.", 401)
    digest = hash_token(raw_token.strip())
    token_row = session.scalar(select(ApiToken).where(ApiToken.token_hash == digest))
    if token_row is None or token_row.revoked_at is not None:
        raise ServiceError("UNAUTHORIZED", "Invalid or revoked bearer token.", 401)
    if token_row.expires_at is not None and token_row.expires_at <= utcnow():
        raise ServiceError("UNAUTHORIZED", "Bearer token has expired.", 401)
    user = session.get(User, token_row.user_id)
    if user is None:
        raise ServiceError("UNAUTHORIZED", "User not found for token.", 401)
    return user


def create_user_token(session: Session, user: User, label: str) -> tuple[ApiToken, str]:
    token_row, raw_token = issue_api_token(session, user, label=label)
    session.commit()
    session.refresh(token_row)
    return token_row, raw_token


def list_user_tokens(session: Session, user: User) -> list[ApiToken]:
    stmt = (
        select(ApiToken)
        .where(ApiToken.user_id == user.id)
        .order_by(ApiToken.created_at.desc())
    )
    return list(session.scalars(stmt).all())


def revoke_user_token(session: Session, user: User, token_id: uuid.UUID) -> None:
    token_row = session.scalar(
        select(ApiToken).where(ApiToken.id == token_id, ApiToken.user_id == user.id)
    )
    if token_row is None:
        raise ServiceError("TOKEN_NOT_FOUND", "API token not found.", 404)
    token_row.revoked_at = utcnow()
    session.commit()


def update_profile(session: Session, user: User, req: ProfileUpdateRequest) -> User:
    changed = False
    if req.name is not None:
        user.name = req.name.strip()
        changed = True
    if req.address is not None:
        user.address = req.address.strip()
        changed = True
    if req.city is not None:
        city = normalize_city(req.city)
        user.city = city
        if req.lat is None and req.lng is None:
            user.lat, user.lng = get_city_coords(city)
        changed = True
    if req.lat is not None:
        user.lat = req.lat
        changed = True
    if req.lng is not None:
        user.lng = req.lng
        changed = True
    if req.diet is not None:
        user.diet = req.diet
        changed = True
    if req.allergens is not None:
        user.allergens = canonicalize_allergens(req.allergens)
        changed = True
    if req.clear_default_budget:
        user.default_budget = None
        changed = True
    elif req.default_budget is not None:
        user.default_budget = req.default_budget
        changed = True

    if changed:
        # Incrementing profile_version invalidates any outstanding order confirmation IDs.
        user.profile_version += 1
        user.updated_at = utcnow()
        session.commit()
        session.refresh(user)
    return user
