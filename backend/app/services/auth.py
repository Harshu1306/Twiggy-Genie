from __future__ import annotations

import hashlib
import secrets
import uuid

from pwdlib import PasswordHash
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import ApiToken, ChatSession, User, utcnow
from app.schemas.auth import (
    EvalTokenRequest,
    LoginRequest,
    ProfileUpdateRequest,
    ProfileUpdateResponse,
    SignupRequest,
)
from app.services import cart as cart_service
from app.services.errors import ServiceError
from app.services.geo import (
    default_city_address,
    get_city_coords,
    normalize_city,
    resolve_location_for_city,
)
from app.services.guardrails import (
    DATASET_ALLERGENS,
    canonicalize_allergens,
    find_unsupported_allergens,
    normalize_disliked_foods,
    resolve_allergen_inputs,
)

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
            "An account with this email already exists. Please sign in instead.",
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
    try:
        session.flush()
        _, raw_token = issue_api_token(session, user, label="session")
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise ServiceError(
            "EMAIL_EXISTS",
            "An account with this email already exists. Please sign in instead.",
            409,
        ) from exc
    session.refresh(user)
    return user, raw_token


def login(session: Session, req: LoginRequest) -> tuple[User, str]:
    email_norm = req.email.strip().lower()
    user = session.scalar(select(User).where(User.email == email_norm))
    if user is None:
        raise ServiceError(
            "INVALID_CREDENTIALS",
            "Incorrect email or password",
            401,
            extra={"account_exists": False},
        )
    if not verify_password(req.password, user.password_hash):
        raise ServiceError(
            "INVALID_CREDENTIALS",
            "Incorrect email or password",
            401,
            extra={"account_exists": True},
        )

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


def update_profile(
    session: Session, user: User, req: ProfileUpdateRequest
) -> ProfileUpdateResponse:
    changed = False
    warnings: list[str] = []
    unmatched_allergens: list[str] = []
    location_fallback_used = False

    if req.name is not None:
        cleaned_name = req.name.strip()
        if cleaned_name != user.name:
            user.name = cleaned_name
            changed = True

    target_city = normalize_city(req.city) if req.city is not None else user.city
    if req.city is not None and target_city != user.city:
        user.city = target_city
        changed = True

    if req.address is not None:
        cleaned_addr = req.address.strip() or default_city_address(target_city)
        if cleaned_addr != user.address:
            user.address = cleaned_addr
            changed = True
    elif req.city is not None and user.address.startswith("City Center,"):
        user.address = default_city_address(target_city)
        changed = True

    if req.lat is not None and req.lng is not None:
        resolved_lat, resolved_lng, fell_back = resolve_location_for_city(
            target_city, req.lat, req.lng
        )
        location_fallback_used = fell_back
        if fell_back:
            warnings.append(
                f"Your current location is far from {target_city}, so we are using "
                f"{target_city}'s default location."
            )
        if resolved_lat != user.lat or resolved_lng != user.lng:
            user.lat, user.lng = resolved_lat, resolved_lng
            changed = True
    elif req.city is not None:
        default_lat, default_lng = get_city_coords(target_city)
        if default_lat != user.lat or default_lng != user.lng:
            user.lat, user.lng = default_lat, default_lng
            changed = True

    if req.diet is not None and req.diet != user.diet:
        user.diet = req.diet
        changed = True

    if req.allergens is not None or req.allergen_text is not None:
        base_allergens = req.allergens if req.allergens is not None else list(user.allergens or [])
        matched, unmatched = resolve_allergen_inputs(base_allergens, req.allergen_text)
        unmatched_allergens = unmatched
        persisted_allergens = canonicalize_allergens([*matched, *unmatched])
        if unmatched:
            supported = ", ".join(sorted(DATASET_ALLERGENS))
            warnings.append(
                f"We cannot guarantee safety for: {', '.join(unmatched)}. "
                f"Our menu dataset only tracks these allergens: {supported}. "
                "Dish recommendations and ordering are blocked until untracked allergens are "
                "removed from your profile."
            )
        if persisted_allergens != list(user.allergens or []):
            user.allergens = persisted_allergens
            changed = True
    else:
        unmatched_allergens = find_unsupported_allergens(user.allergens)
        if unmatched_allergens:
            supported = ", ".join(sorted(DATASET_ALLERGENS))
            warnings.append(
                f"We cannot guarantee safety for: {', '.join(unmatched_allergens)}. "
                f"Our menu dataset only tracks these allergens: {supported}. "
                "Dish recommendations and ordering are blocked until untracked allergens are "
                "removed from your profile."
            )

    if req.disliked_foods is not None or req.disliked_foods_text is not None:
        new_disliked = normalize_disliked_foods(req.disliked_foods, req.disliked_foods_text)
        if new_disliked != list(user.disliked_foods or []):
            user.disliked_foods = new_disliked
            changed = True

    if req.clear_default_budget:
        if user.default_budget is not None:
            user.default_budget = None
            changed = True
    elif req.default_budget is not None and req.default_budget != user.default_budget:
        user.default_budget = req.default_budget
        changed = True

    target_configured = (
        req.preferences_configured if req.preferences_configured is not None else True
    )
    if user.preferences_configured != target_configured:
        user.preferences_configured = target_configured
        changed = True

    removed_cart_items: list[str] = []
    if changed:
        # 1. Bump profile_version -> invalidates every pending OrderConfirmation via cart_hash.
        user.profile_version += 1
        user.updated_at = utcnow()
        # 2. Clear pending confirmation state on all active Genie chat sessions for this user.
        session.execute(
            update(ChatSession)
            .where(ChatSession.user_id == user.id)
            .values(
                pending_confirmation_id=None,
                pending_confirmation_step=0,
                pending_budget_override_needed=False,
            )
        )
        session.flush()
        # 3. Recheck the current cart against updated preferences & remove incompatible items.
        removed_cart_items, cart_warnings, cart_summary = (
            cart_service.recheck_cart_after_profile_update(session, user)
        )
        warnings.extend(cart_warnings)
        session.commit()
        session.refresh(user)
    else:
        cart_summary = cart_service.view_cart(session, user)

    return ProfileUpdateResponse(
        id=user.id,
        email=user.email,
        name=user.name,
        address=user.address,
        city=user.city,
        lat=user.lat,
        lng=user.lng,
        diet=user.diet,  # type: ignore[arg-type]
        allergens=list(user.allergens or []),
        disliked_foods=list(user.disliked_foods or []),
        default_budget=user.default_budget,
        preferences_configured=user.preferences_configured,
        profile_version=user.profile_version,
        created_at=user.created_at,
        unmatched_allergens=unmatched_allergens,
        warnings=warnings,
        removed_cart_items=removed_cart_items,
        location_fallback_used=location_fallback_used,
        cart=cart_summary.model_dump(mode="json"),
    )
