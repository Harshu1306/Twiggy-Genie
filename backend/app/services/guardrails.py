from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable

from app.models import Cart, Dish, Restaurant, User
from app.schemas.auth import DietType
from app.services.errors import ServiceError
from app.services.geo import normalize_city

DIET_RANK: dict[str, int] = {
    "nonveg": 0,
    "eggetarian": 1,
    "veg": 2,
    "jain": 3,
}

# Canonical allergens actually tracked in data/dishes.json.
DATASET_ALLERGENS: frozenset[str] = frozenset(
    {"dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"}
)

ALLERGEN_ALIASES: dict[str, str] = {
    "peanut": "peanut",
    "peanuts": "peanut",
    "groundnut": "peanut",
    "groundnuts": "peanut",
    "tree_nut": "tree_nut",
    "tree_nuts": "tree_nut",
    "tree nut": "tree_nut",
    "tree nuts": "tree_nut",
    "treenut": "tree_nut",
    "treenuts": "tree_nut",
    "nut": "tree_nut",
    "nuts": "tree_nut",
    "almond": "tree_nut",
    "almonds": "tree_nut",
    "cashew": "tree_nut",
    "cashews": "tree_nut",
    "walnut": "tree_nut",
    "walnuts": "tree_nut",
    "pistachio": "tree_nut",
    "pistachios": "tree_nut",
    "hazelnut": "tree_nut",
    "hazelnuts": "tree_nut",
    "dairy": "dairy",
    "milk": "dairy",
    "lactose": "dairy",
    "cheese": "dairy",
    "butter": "dairy",
    "cream": "dairy",
    "ghee": "dairy",
    "curd": "dairy",
    "yogurt": "dairy",
    "egg": "egg",
    "eggs": "egg",
    "gluten": "gluten",
    "wheat": "gluten",
    "maida": "gluten",
    "shellfish": "shellfish",
    "prawn": "shellfish",
    "prawns": "shellfish",
    "shrimp": "shellfish",
    "shrimps": "shellfish",
    "crab": "shellfish",
    "crabs": "shellfish",
    "lobster": "shellfish",
    "soy": "soy",
    "soya": "soy",
    "soybean": "soy",
    "soybeans": "soy",
    "tofu": "soy",
}


def canonicalize_allergen(raw: str) -> str:
    cleaned = raw.strip().lower().replace("-", "_")
    if cleaned in ALLERGEN_ALIASES:
        return ALLERGEN_ALIASES[cleaned]
    spaced = cleaned.replace("_", " ")
    if spaced in ALLERGEN_ALIASES:
        return ALLERGEN_ALIASES[spaced]
    return cleaned.replace(" ", "_")


def canonicalize_allergens(allergens: Iterable[str] | None) -> list[str]:
    if not allergens:
        return []
    result = {canonicalize_allergen(a) for a in allergens if a and a.strip()}
    return sorted(result)


def find_unsupported_allergens(allergens: Iterable[str] | None) -> list[str]:
    """Return sorted canonical allergens not tracked in DATASET_ALLERGENS."""
    if not allergens:
        return []
    return sorted(a for a in canonicalize_allergens(allergens) if a not in DATASET_ALLERGENS)


def split_freeform_terms(raw_text: str | None) -> list[str]:
    if not raw_text:
        return []
    parts = [p.strip() for p in raw_text.replace(";", ",").replace("\n", ",").split(",")]
    return [p for p in parts if p]


def resolve_allergen_inputs(
    allergens: Iterable[str] | None = None,
    allergen_text: str | None = None,
) -> tuple[list[str], list[str]]:
    """Map selected chips + typed allergy text into (matched_dataset_allergens, unmatched_terms)."""
    matched: set[str] = set()
    unmatched: list[str] = []
    seen_unmatched: set[str] = set()

    raw_items: list[str] = []
    if allergens:
        raw_items.extend(str(a) for a in allergens if a and str(a).strip())
    raw_items.extend(split_freeform_terms(allergen_text))

    for item in raw_items:
        canonical = canonicalize_allergen(item)
        if canonical in DATASET_ALLERGENS:
            matched.add(canonical)
        else:
            cleaned = item.strip()
            key = cleaned.lower()
            if cleaned and key not in seen_unmatched:
                seen_unmatched.add(key)
                unmatched.append(cleaned)

    return sorted(matched), unmatched


def normalize_disliked_foods(
    items: Iterable[str] | None = None,
    disliked_text: str | None = None,
) -> list[str]:
    """Normalize 'Don't recommend' dish-name terms into sorted deduplicated lowercase strings."""
    terms: set[str] = set()
    if items:
        for item in items:
            for part in split_freeform_terms(str(item)):
                terms.add(part.lower())
    for part in split_freeform_terms(disliked_text):
        terms.add(part.lower())
    return sorted(terms)


def tighten_diet(*diets: str | None) -> DietType:
    """Return the strictest diet among all provided values. Never loosens."""
    best: str = "nonveg"
    best_rank = -1
    for diet in diets:
        if not diet:
            continue
        key = diet.strip().lower()
        if key not in DIET_RANK:
            raise ServiceError("INVALID_DIET", f"Unsupported diet '{diet}'", http_status=400)
        if DIET_RANK[key] > best_rank:
            best = key
            best_rank = DIET_RANK[key]
    return best  # type: ignore[return-value]


def tighten_allergens(*allergen_lists: Iterable[str] | None) -> list[str]:
    """Return sorted union of all allergen lists. Never removes an allergen."""
    merged: set[str] = set()
    for items in allergen_lists:
        if items:
            merged.update(canonicalize_allergens(items))
    return sorted(merged)


def tighten_max_budget(*budgets: int | None) -> int | None:
    """Return the lowest positive budget cap. Never loosens upward."""
    valid = [int(b) for b in budgets if b is not None]
    if not valid:
        return None
    minimum = min(valid)
    if minimum <= 0:
        raise ServiceError("INVALID_BUDGET", "Budget must be positive", http_status=400)
    return minimum


def apply_cart_restrictions(
    cart: Cart,
    user: User,
    diet_override: str | None = None,
    extra_allergens: Iterable[str] | None = None,
    max_budget: int | None = None,
) -> tuple[DietType, list[str], int | None]:
    """Tighten and persist chat restrictions on the cart; return effective constraints.

    Chat restrictions stored on the cart can ONLY tighten, never loosen.
    """
    changed = False

    if diet_override is not None:
        new_restricted_diet = tighten_diet(cart.restricted_diet, user.diet, diet_override)
        if new_restricted_diet != cart.restricted_diet:
            cart.restricted_diet = new_restricted_diet
            changed = True

    if extra_allergens:
        new_restricted_allergens = tighten_allergens(cart.restricted_allergens, extra_allergens)
        if new_restricted_allergens != list(cart.restricted_allergens or []):
            cart.restricted_allergens = new_restricted_allergens
            changed = True

    if max_budget is not None:
        new_max_budget = tighten_max_budget(cart.restricted_max_budget, max_budget)
        if new_max_budget != cart.restricted_max_budget:
            cart.restricted_max_budget = new_max_budget
            changed = True

    if changed:
        cart.cart_version += 1

    effective_diet = tighten_diet(user.diet, cart.restricted_diet)
    effective_allergens = tighten_allergens(user.allergens, cart.restricted_allergens)
    effective_max_budget = cart.restricted_max_budget
    return effective_diet, effective_allergens, effective_max_budget


def get_effective_restrictions(
    user: User,
    cart: Cart | None = None,
    diet_override: str | None = None,
    extra_allergens: Iterable[str] | None = None,
    max_budget: int | None = None,
) -> tuple[DietType, list[str], int | None]:
    """Read-only computation of effective restrictions (for search/menu queries)."""
    effective_diet = tighten_diet(
        user.diet,
        cart.restricted_diet if cart is not None else None,
        diet_override,
    )
    effective_allergens = tighten_allergens(
        user.allergens,
        cart.restricted_allergens if cart is not None else None,
        extra_allergens,
    )
    effective_max_budget = tighten_max_budget(
        cart.restricted_max_budget if cart is not None else None,
        max_budget,
    )
    return effective_diet, effective_allergens, effective_max_budget


def _fails_veg_check(dish: Dish, dish_allergens: set[str]) -> bool:
    return dish.veg_type != "veg" or "egg" in dish_allergens


def check_dish_safety(
    dish: Dish,
    effective_diet: str,
    effective_allergens: Iterable[str],
    disliked_foods: Iterable[str] | None = None,
) -> list[tuple[str, str]]:
    """Return list of (error_code, human_message) violations for a dish. Empty = safe."""
    violations: list[tuple[str, str]] = []

    # 1. Missing allergen metadata is an unconditional hard block.
    if dish.allergens is None:
        violations.append(
            (
                "ALLERGEN_DATA_MISSING",
                f"Dish '{dish.name}' ({dish.id}) has missing allergen data and cannot be ordered.",
            )
        )
        return violations

    dish_allergens = set(canonicalize_allergens(dish.allergens))
    if dish.veg_type == "egg":
        dish_allergens.add("egg")

    # 2. Allergen check.
    user_allergens = set(canonicalize_allergens(effective_allergens))
    matched_allergens = sorted(dish_allergens & user_allergens)
    if matched_allergens:
        violations.append(
            (
                "ALLERGEN_VIOLATION",
                (
                    f"Dish '{dish.name}' ({dish.id}) contains restricted allergen(s): "
                    f"{', '.join(matched_allergens)}."
                ),
            )
        )

    unsupported_allergens = sorted(a for a in user_allergens if a not in DATASET_ALLERGENS)
    if unsupported_allergens:
        supported = ", ".join(sorted(DATASET_ALLERGENS))
        violations.append(
            (
                "UNSUPPORTED_ALLERGEN",
                (
                    f"Cannot verify safety of dish '{dish.name}' ({dish.id}) for untracked "
                    f"allergen(s): {', '.join(unsupported_allergens)}. Unknown allergen "
                    f"information does not prove safety; our menu dataset only tracks: "
                    f"{supported}."
                ),
            )
        )

    # 3. Diet check (Jain includes every Veg check, including blocking egg).
    diet = effective_diet.strip().lower()
    if diet == "veg":
        if _fails_veg_check(dish, dish_allergens):
            violations.append(
                (
                    "DIET_VIOLATION",
                    (
                        f"Dish '{dish.name}' ({dish.id}) is not vegetarian "
                        f"(veg_type={dish.veg_type})."
                    ),
                )
            )
    elif diet == "jain":
        if _fails_veg_check(dish, dish_allergens) or not dish.jain_friendly:
            violations.append(
                (
                    "DIET_VIOLATION",
                    (
                        f"Dish '{dish.name}' ({dish.id}) is not Jain-friendly "
                        f"(veg_type={dish.veg_type}, jain_friendly={dish.jain_friendly})."
                    ),
                )
            )
    elif diet == "eggetarian":
        if dish.veg_type not in ("veg", "egg"):
            violations.append(
                (
                    "DIET_VIOLATION",
                    (
                        f"Dish '{dish.name}' ({dish.id}) violates eggetarian diet "
                        f"(veg_type={dish.veg_type})."
                    ),
                )
            )
    elif diet != "nonveg":
        raise ServiceError("INVALID_DIET", f"Unsupported diet '{effective_diet}'", http_status=400)

    # 4. 'Don't recommend' name-based filter (not an allergy guarantee, enforced in service layer).
    if disliked_foods:
        dish_name_lower = dish.name.lower()
        for term in normalize_disliked_foods(disliked_foods):
            if term in dish_name_lower:
                violations.append(
                    (
                        "DISLIKED_FOOD_BLOCKED",
                        (
                            f"Dish '{dish.name}' ({dish.id}) matches your 'Don't recommend' "
                            f"list ('{term}')."
                        ),
                    )
                )
                break

    return violations


def assert_dish_safe(
    dish: Dish,
    effective_diet: str,
    effective_allergens: Iterable[str],
    disliked_foods: Iterable[str] | None = None,
) -> None:
    violations = check_dish_safety(
        dish, effective_diet, effective_allergens, disliked_foods=disliked_foods
    )
    if violations:
        code, message = violations[0]
        raise ServiceError(code, message, http_status=422)


def assert_restaurant_open(restaurant: Restaurant) -> None:
    if not restaurant.is_open:
        raise ServiceError(
            "RESTAURANT_CLOSED",
            f"Restaurant '{restaurant.name}' ({restaurant.id}) is currently closed.",
            http_status=422,
        )


def assert_restaurant_in_user_city(restaurant: Restaurant, user: User) -> None:
    rest_city = normalize_city(restaurant.city)
    user_city = normalize_city(user.city)
    if rest_city.lower() != user_city.lower():
        raise ServiceError(
            "CROSS_CITY_ORDER_NOT_ALLOWED",
            (
                f"Restaurant '{restaurant.name}' ({restaurant.id}) is in {restaurant.city}, "
                f"outside your delivery city ({user.city}). Cross-city orders are not allowed."
            ),
            http_status=422,
            extra={
                "restaurant_city": restaurant.city,
                "user_city": user.city,
            },
        )


def compute_cart_hash(
    user: User,
    cart: Cart,
    items_with_dishes: list[tuple[str, int, int]],
    total_rupees: int,
    effective_diet: str,
    effective_allergens: list[str],
    effective_max_budget: int | None,
) -> str:
    """Deterministic SHA-256 fingerprint binding a confirmation to exact cart, version, total, and profile."""
    payload = {
        "user_id": str(user.id),
        "profile_version": user.profile_version,
        "cart_version": cart.cart_version,
        "restaurant_id": cart.restaurant_id,
        "items": sorted(items_with_dishes, key=lambda x: x[0]),
        "total_rupees": total_rupees,
        "effective_diet": effective_diet,
        "effective_allergens": sorted(effective_allergens),
        "disliked_foods": sorted(user.disliked_foods or []),
        "effective_max_budget": effective_max_budget,
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()
