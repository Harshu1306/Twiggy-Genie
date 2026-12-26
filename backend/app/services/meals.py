from __future__ import annotations

import re
from typing import Literal

MealCategory = Literal["main_meal", "snack", "dessert"]

_DESSERT_KEYWORDS = (
    "gulab jamun",
    "rasmalai",
    "brownie",
    "custard",
    "chikki",
    "kheer",
    "halwa",
    "kulfi",
    "ice cream",
    "cake",
    "pastry",
    "jalebi",
    "laddu",
    "ladoo",
    "barfi",
    "payasam",
    "mousse",
    "tiramisu",
    "pudding",
    "waffle",
    "dessert",
    "sweet",
)

_SNACK_KEYWORDS = (
    "dabeli",
    "vada pav",
    "bhel",
    "pani puri",
    "sev puri",
    "dahi puri",
    "chaat",
    "samosa",
    "kachori",
    "pakora",
    "pakoda",
    "bhajji",
    "medu vada",
    "kathi roll",
    "spring roll",
    "momo",
    "fries",
    "tikki",
    "cutlet",
    "pav bhaji",
    "sandwich",
    "puff",
    "nachos",
)

_MAIN_MEAL_KEYWORDS = (
    "biryani",
    "thali",
    "rice",
    "pulao",
    "pulav",
    "khichdi",
    "dosa",
    "idli",
    "upma",
    "uttapam",
    "pongal",
    "noodles",
    "curry",
    "masala",
    "dal",
    "chole",
    "bhature",
    "paratha",
    "roti",
    "naan",
    "kulcha",
    "meals",
    "meal",
    "bowl",
    "chettinad",
    "paneer",
    "korma",
    "manchurian",
    "chicken",
    "mutton",
    "fish",
    "crab",
    "prawn",
    "salad",
)

_MAIN_MEAL_CUISINES = frozenset(
    {"biryani", "north indian", "south indian", "chinese", "seafood", "healthy"}
)
_SNACK_CUISINES = frozenset({"street food", "snacks", "chaat"})
_DESSERT_CUISINES = frozenset({"desserts", "dessert", "bakery", "sweets"})


def classify_dish_meal_category(dish_name: str, cuisine: str | None = None) -> MealCategory:
    """Classify a dish into main_meal, snack, or dessert using dish name and cuisine."""
    name_low = (dish_name or "").strip().lower()
    cuisine_low = (cuisine or "").strip().lower()

    if cuisine_low in _DESSERT_CUISINES or any(k in name_low for k in _DESSERT_KEYWORDS):
        return "dessert"

    if any(k in name_low for k in _SNACK_KEYWORDS):
        return "snack"

    if any(k in name_low for k in _MAIN_MEAL_KEYWORDS):
        return "main_meal"

    if cuisine_low in _SNACK_CUISINES:
        return "snack"
    if cuisine_low in _MAIN_MEAL_CUISINES:
        return "main_meal"
    return "main_meal"


def classify_cuisine_meal_category(cuisine: str | None) -> MealCategory:
    """Classify a restaurant's primary meal category from its cuisine."""
    cuisine_low = (cuisine or "").strip().lower()
    if cuisine_low in _DESSERT_CUISINES:
        return "dessert"
    if cuisine_low in _SNACK_CUISINES:
        return "snack"
    return "main_meal"


def detect_requested_meal_category(user_text: str) -> MealCategory | None:
    """Infer whether the user is asking for a main_meal, snack, or dessert."""
    low = (user_text or "").strip().lower()
    if not low:
        return None

    # Explicit snack or dessert requests take priority when stated directly (English + Hinglish).
    if re.search(
        r"\b(?:dessert|desserts|sweet|sweets|mithai|meetha|mitha|ice cream|brownie|gulab jamun|"
        r"rasmalai|custard|chikki|cake)\b",
        low,
    ):
        return "dessert"

    if re.search(
        r"\b(?:snack|snacks|snacking|nashta|nasta|chaat|street food|dabeli|vada pav|pav bhaji|"
        r"bhel|pani puri|sev puri|dahi puri|samosa|kachori|pakora|pakoda|bhajji|medu vada|"
        r"kathi roll|quick bite|evening bite|tea[- ]time|chai\s+ke\s+saath)\b",
        low,
    ):
        return "snack"

    if re.search(
        r"\b(?:lunch|dinner|filling|proper meal|full meal|main meal|main course|"
        r"meals?|thali|biryani|dosa|curry|rice|khichdi|noodles|paratha|hungry|"
        r"dopahar\s+ka\s+khana|raat\s+ka\s+khana|pet\s+bhar|bhojan)\b",
        low,
    ):
        return "main_meal"

    return None


_SPECIFIC_DISH_TERMS = (
    "prawn curry",
    "egg fried rice",
    "fried rice",
    "hakka noodles",
    "masala dosa",
    "paneer biryani",
    "chicken biryani",
    "mutton biryani",
    "egg biryani",
    "veg biryani",
    "biryani",
    "dosa",
    "idli",
    "upma",
    "thali",
    "khichdi",
    "dal makhani",
    "kadai paneer",
    "paneer butter masala",
    "chilli paneer",
    "chole bhature",
    "aloo paratha",
    "paratha",
    "manchurian",
    "noodles",
    "gulab jamun",
    "rasmalai",
    "brownie",
    "custard",
    "chikki",
    "vada pav",
    "pav bhaji",
    "dabeli",
    "bhel puri",
    "pani puri",
    "kathi roll",
    "medu vada",
    "fish fry",
    "crab masala",
    "salad",
    "bowl",
    "paneer",
    "curry",
)


_SWAP_TARGET_RE = re.compile(
    r"\b(?:swap|replace|change|switch)\s+(?:out\s+)?.+?\b(?:for|with|to)\s+(.+)$",
    re.IGNORECASE,
)
_REMOVE_OR_NEGATE_RE = re.compile(
    r"\b(?:remove|drop|delete|without|no|skip|avoid)\s+(?:the\s+|my\s+|any\s+)?[a-z]+(?:\s+[a-z]+)?",
    re.IGNORECASE,
)


def extract_requested_dish_keyword(user_text: str) -> str | None:
    """Return the specific dish term named by the user (e.g. 'biryani', 'dosa'), else None.

    For swap/replace requests like 'swap the paneer for something less spicy', only the
    replacement target ('something less spicy') is inspected so the removed dish ('paneer')
    is never treated as the requested search query.
    """
    low = (user_text or "").strip().lower()
    if not low:
        return None
    swap_match = _SWAP_TARGET_RE.search(low)
    if swap_match:
        low = swap_match.group(1).strip()
    low = _REMOVE_OR_NEGATE_RE.sub(" ", low)
    for term in _SPECIFIC_DISH_TERMS:
        if re.search(rf"\b{re.escape(term)}s?\b", low):
            if term == "veg biryani":
                return "biryani"
            return term
    return None
