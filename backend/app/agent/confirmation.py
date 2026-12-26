from __future__ import annotations

import re
from dataclasses import dataclass

from app.schemas.auth import DietType
from app.services.guardrails import canonicalize_allergens, tighten_diet

# Phrases that indicate an unambiguous affirmative confirmation from the user.
_AFFIRMATIVE_PATTERNS = (
    r"^yes\b",
    r"^yeah\b",
    r"^yep\b",
    r"^yup\b",
    r"^haan\b",
    r"^haanji\b",
    r"^ha\b",
    r"^ok\s*,?\s*(yes|confirm|place|go ahead|order|do it)\b",
    r"^okay\s*,?\s*(yes|confirm|place|go ahead|order|do it)\b",
    r"^sure\s*,?\s*(yes|confirm|place|go ahead|order|do it)?$",
    r"^confirm\b",
    r"^confirmed\b",
    r"^go ahead\b",
    r"^place\s+(it|the\s+order|my\s+order)\b",
    r"^order\s+it\b",
    r"^proceed\b",
)

# Any negation, question mark, or cart-modification intent disqualifies confirmation.
_DISQUALIFIER_WORDS = (
    "no",
    "not",
    "don't",
    "dont",
    "cancel",
    "wait",
    "stop",
    "change",
    "swap",
    "instead",
    "remove",
    "add",
    "make it",
    "less",
    "more",
    "different",
    "other",
    "actually",
    "but",
    "however",
    "except",
)

_ALLERGEN_TRIGGERS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(
            r"\b(?:no|without|avoid|allergic to|allergy to|free of)\s+(?:any\s+)?peanuts?\b|"
            r"\bpeanut[- ]free\b",
            re.IGNORECASE,
        ),
        "peanut",
    ),
    (
        re.compile(
            r"\b(?:no|without|avoid|allergic to|allergy to|free of)\s+(?:any\s+)?"
            r"(?:tree[- ]?nuts?|nuts|almonds?|cashews?)\b|\bnut[- ]free\b",
            re.IGNORECASE,
        ),
        "tree_nut",
    ),
    (
        re.compile(
            r"\b(?:no|without|avoid|allergic to|allergy to|free of)\s+(?:any\s+)?"
            r"(?:dairy|milk|lactose)\b|\bdairy[- ]free\b|\blactose[- ]free\b",
            re.IGNORECASE,
        ),
        "dairy",
    ),
    (
        re.compile(
            r"\b(?:no|without|avoid|allergic to|allergy to|free of)\s+(?:any\s+)?eggs?\b|"
            r"\begg[- ]free\b|\beggless\b",
            re.IGNORECASE,
        ),
        "egg",
    ),
    (
        re.compile(
            r"\b(?:no|without|avoid|allergic to|allergy to|free of)\s+(?:any\s+)?"
            r"(?:gluten|wheat)\b|\bgluten[- ]free\b",
            re.IGNORECASE,
        ),
        "gluten",
    ),
    (
        re.compile(
            r"\b(?:no|without|avoid|allergic to|allergy to|free of)\s+(?:any\s+)?"
            r"(?:shellfish|prawns?|shrimps?|crabs?)\b|\bshellfish[- ]free\b",
            re.IGNORECASE,
        ),
        "shellfish",
    ),
    (
        re.compile(
            r"\b(?:no|without|avoid|allergic to|allergy to|free of)\s+(?:any\s+)?"
            r"(?:soy|soya|soybeans?)\b|\bsoy[- ]free\b",
            re.IGNORECASE,
        ),
        "soy",
    ),
]

_BUDGET_PATTERN = re.compile(
    r"(?:\b(?:under|below|within|max(?:imum)?|up to|upto|budget(?:\s+of)?)\s*"
    r"(?:rs\.?|inr|₹)?\s*(\d{2,5}))\b(?!\s*(?:min|mins|minutes|km|hrs|hours))",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ExtractedRestrictions:
    diet_override: DietType | None = None
    extra_allergens: list[str] = ()  # type: ignore[assignment]
    max_budget: int | None = None


def extract_chat_restrictions(text: str) -> ExtractedRestrictions:
    """Deterministically extract diet, allergen, and budget restrictions stated in chat."""
    lower = text.lower()
    diet: DietType | None = None

    if re.search(r"\bjain\b", lower):
        diet = tighten_diet(diet, "jain")
    elif re.search(
        r"\b(?:i(?:'m| am)\s+veg(?:etarian)?|veg(?:etarian)?\s+(?:only|today|dinner|lunch|food|meal)|"
        r"pure\s+veg|strictly\s+veg)\b",
        lower,
    ):
        diet = tighten_diet(diet, "veg")
    elif re.search(r"\beggetarian\b", lower):
        diet = tighten_diet(diet, "eggetarian")

    found_allergens: list[str] = []
    for pattern, canonical in _ALLERGEN_TRIGGERS:
        if pattern.search(text):
            found_allergens.append(canonical)

    budgets = [int(m.group(1)) for m in _BUDGET_PATTERN.finditer(text) if int(m.group(1)) >= 50]
    max_budget = min(budgets) if budgets else None

    return ExtractedRestrictions(
        diet_override=diet,
        extra_allergens=canonicalize_allergens(found_allergens),
        max_budget=max_budget,
    )


def is_explicit_confirmation(text: str) -> bool:
    """Code-level check: returns True ONLY if user's latest message explicitly confirms."""
    cleaned = text.strip().lower()
    if not cleaned or "?" in cleaned or len(cleaned) > 120:
        return False

    # Reject if any negation or modification keyword appears as a standalone phrase.
    for word in _DISQUALIFIER_WORDS:
        if re.search(rf"\b{re.escape(word)}\b", cleaned):
            return False

    return any(re.search(pat, cleaned) for pat in _AFFIRMATIVE_PATTERNS)


def is_budget_override_confirmation(text: str) -> bool:
    """Returns True if user explicitly agrees to exceed their profile default budget."""
    if is_explicit_confirmation(text):
        return True
    cleaned = text.strip().lower()
    if "?" in cleaned:
        return False
    for bad in ("no", "don't", "dont", "cancel", "stop", "keep under"):
        if re.search(rf"\b{re.escape(bad)}\b", cleaned):
            return False
    return bool(
        re.search(
            r"\b(?:override|exceed|go over|ignore budget|that(?:'s| is) fine|fine by me|"
            r"ok(?:ay)?\s+with\s+that|approve)\b",
            cleaned,
        )
    )
