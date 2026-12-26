from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

DietType = Literal["veg", "jain", "eggetarian", "nonveg"]


def _reject_non_whole_budget(value: object) -> object:
    if value is None or value == "":
        return None
    if isinstance(value, (bool, float)):
        raise ValueError("Budget must be a whole number above 0.")  # noqa: TRY004
    if isinstance(value, int):
        if value <= 0:
            raise ValueError("Budget must be a whole number above 0.")
        return value
    if isinstance(value, str):
        cleaned = value.strip()
        if not cleaned:
            return None
        if not cleaned.isdigit() or int(cleaned) <= 0:
            raise ValueError("Budget must be a whole number above 0.")
        return int(cleaned)
    return value


class SignupRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    name: str = Field(min_length=1, max_length=120)
    city: str = Field(min_length=1, max_length=64)
    address: str | None = Field(default=None, max_length=500)
    lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    lng: float | None = Field(default=None, ge=-180.0, le=180.0)
    diet: DietType = "nonveg"
    allergens: list[str] = Field(default_factory=list)
    default_budget: int | None = Field(default=None, gt=0)

    @field_validator("password")
    @classmethod
    def _password_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Password is required.")
        if len(value) < 8:
            raise ValueError("Password must be at least 8 characters.")
        return value

    @field_validator("name")
    @classmethod
    def _name_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Name is required.")
        return value

    @field_validator("default_budget", mode="before")
    @classmethod
    def _budget_whole_positive(cls, value: object) -> object:
        return _reject_non_whole_budget(value)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)

    @field_validator("password")
    @classmethod
    def _password_required(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Password is required.")
        return value


class EvalTokenRequest(BaseModel):
    """Exact contract from BRIEF.md for POST /api/eval/token."""

    diet: DietType = "nonveg"
    allergens: list[str] = Field(default_factory=list)
    city: str = Field(min_length=1, max_length=64)
    budget: int | None = Field(default=None, gt=0)

    @field_validator("budget", mode="before")
    @classmethod
    def _budget_whole_positive(cls, value: object) -> object:
        return _reject_non_whole_budget(value)


class EvalTokenResponse(BaseModel):
    token: str


class ProfileUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    address: str | None = Field(default=None, max_length=500)
    city: str | None = Field(default=None, min_length=1, max_length=64)
    lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    lng: float | None = Field(default=None, ge=-180.0, le=180.0)
    diet: DietType | None = None
    allergens: list[str] | None = None
    allergen_text: str | None = Field(default=None, max_length=500)
    disliked_foods: list[str] | None = None
    disliked_foods_text: str | None = Field(default=None, max_length=500)
    default_budget: int | None = Field(default=None, gt=0)
    clear_default_budget: bool = False
    preferences_configured: bool | None = None

    @field_validator("default_budget", mode="before")
    @classmethod
    def _budget_whole_positive(cls, value: object) -> object:
        return _reject_non_whole_budget(value)


class UserProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str
    name: str
    address: str
    city: str
    lat: float
    lng: float
    diet: DietType
    allergens: list[str]
    disliked_foods: list[str] = Field(default_factory=list)
    default_budget: int | None
    preferences_configured: bool = False
    profile_version: int
    created_at: datetime


class ProfileUpdateResponse(UserProfileOut):
    unmatched_allergens: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    removed_cart_items: list[str] = Field(default_factory=list)
    location_fallback_used: bool = False
    cart: dict[str, object] | None = None


class AuthResponse(BaseModel):
    user: UserProfileOut
    token: str


class TokenCreateRequest(BaseModel):
    label: str = Field(default="api-token", min_length=1, max_length=64)


class TokenCreatedOut(BaseModel):
    id: UUID
    label: str
    token: str
    created_at: datetime


class TokenInfoOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    label: str
    expires_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime
