from __future__ import annotations

import re
from dataclasses import dataclass

from app.schemas.auth import DietType
from app.services.guardrails import (
    DATASET_ALLERGENS,
    canonicalize_allergen,
    canonicalize_allergens,
    find_unsupported_allergens,
    tighten_diet,
)
from app.services.meals import detect_requested_meal_category, extract_requested_dish_keyword

# Phrases that indicate an unambiguous affirmative order confirmation (English + Hinglish).
# Patterns are anchored to the full utterance so info-seeking messages like
# "yes, show me the menu", "confirm the price", or "yes, tell me the ETA" never confirm.
_POLITE_SUFFIX = r"(?:\s*[,]?\s*(?:please|pls|plz|thanks|thank\s+you|now|again|ji))*"
_AFFIRM_LEAD = (
    r"(?:yes|yeah|yep|yup|haan(?:\s*ji)?|haanji|han(?:\s*ji)?|hanji|ha|"
    r"ji\s+haan|bilkul|pakka|theek\s+hai|thik\s+hai)"
)
_ORDER_ACTION = (
    r"(?:"
    r"yes|yeah|yep|yup|haan(?:\s*ji)?|haanji|bilkul|pakka|"
    r"confirmed|"
    r"confirm(?:\s+(?:it|this|the\s+order|my\s+order|order))?|"
    r"place(?:\s+(?:it|this|the\s+order|my\s+order|order))|"
    r"order(?:\s+(?:it|this|kar\s*do|kardo|karo|bhej\s*do|bhejdo))|"
    r"go\s+ahead(?:\s+(?:and\s+)?(?:place(?:\s+(?:it|this|the\s+order|my\s+order|order))?|"
    r"order(?:\s+(?:it|this))?|confirm(?:\s+(?:it|this|the\s+order|my\s+order|order))?|proceed))?|"
    r"proceed(?:\s+(?:to\s+order|with\s+(?:the\s+|my\s+)?order))?|"
    r"do\s+it|"
    r"(?:order\s+)?kar\s*do|kardo|bhej\s*do|bhejdo"
    r")"
)

_AFFIRMATIVE_PATTERNS = (
    rf"^{_AFFIRM_LEAD}{_POLITE_SUFFIX}[.!]*$",
    rf"^{_AFFIRM_LEAD}(?:\s*[,!]\s*|\s+){_ORDER_ACTION}{_POLITE_SUFFIX}[.!]*$",
    rf"^(?:ok|okay|sure)(?:\s*[,!]\s*|\s+){_ORDER_ACTION}{_POLITE_SUFFIX}[.!]*$",
    rf"^sure{_POLITE_SUFFIX}[.!]*$",
    rf"^(?:confirmed|confirm(?:\s+(?:it|this|the\s+order|my\s+order|order))?){_POLITE_SUFFIX}[.!]*$",
    rf"^place\s+(?:it|this|the\s+order|my\s+order|order){_POLITE_SUFFIX}[.!]*$",
    rf"^order\s+(?:it|this|kar\s*do|kardo|bhej\s*do|bhejdo){_POLITE_SUFFIX}[.!]*$",
    rf"^(?:kar\s*do|kardo|bhej\s*do|bhejdo){_POLITE_SUFFIX}[.!]*$",
    (
        rf"^go\s+ahead(?:\s+(?:and\s+)?(?:place(?:\s+(?:it|this|the\s+order|my\s+order|order))?|"
        rf"order(?:\s+(?:it|this))?|confirm(?:\s+(?:it|this|the\s+order|my\s+order|order))?|"
        rf"proceed))?{_POLITE_SUFFIX}[.!]*$"
    ),
    rf"^proceed(?:\s+(?:to\s+order|with\s+(?:the\s+|my\s+)?order))?{_POLITE_SUFFIX}[.!]*$",
)

# Phrases that indicate an explicit rejection / cancellation of a pending preview (English + Hinglish).
_REJECTION_PATTERNS = (
    r"^no\b",
    r"^nope\b",
    r"^nah\b",
    r"^nahi\b",
    r"^nahin\b",
    r"^na\b",
    r"^mat\s+karo\b",
    r"^order\s+mat\s+karo\b",
    r"^rehne\s*do\b",
    r"^chhodo\b",
    r"^chodo\b",
    r"^cancel\b",
    r"^don'?t\s+(?:order|place|confirm)\b",
)

# Any negation, question, info-request, or cart-modification intent disqualifies confirmation.
_DISQUALIFIER_WORDS = (
    "no",
    "not",
    "don't",
    "dont",
    "nahi",
    "nahin",
    "na",
    "mat",
    "ruko",
    "rehne do",
    "rehnedo",
    "chhodo",
    "chodo",
    "badal",
    "lekin",
    "par",
    "magar",
    "bina",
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
    "kam",
    "zyada",
    "jada",
    "different",
    "other",
    "actually",
    "but",
    "however",
    "except",
    "menu",
    "price",
    "cost",
    "total",
    "eta",
    "time",
    "show",
    "tell",
    "check",
    "see",
    "open",
    "suggest",
    "recommend",
    "what",
    "how",
    "when",
    "where",
    "which",
    "why",
    "whether",
    "if",
    "allergen",
    "allergens",
    "spice",
    "spicy",
    "ingredients",
    "address",
    "cart",
    "option",
    "options",
    "dish",
    "dishes",
    "restaurant",
    "restaurants",
    "override",
    "budget",
)

_ALLERGEN_TRIGGERS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(
            r"\b(?:no|without|avoid|allergic to|allergy to|free of|bina)\s+(?:any\s+)?"
            r"(?:peanuts?|moongfali|mungfali|singdana)\b|"
            r"\b(?:peanuts?|moongfali|mungfali|singdana)\s+(?:nahi|nahin|mat|ke\s+bina)\b|"
            r"\bpeanut[- ]free\b",
            re.IGNORECASE,
        ),
        "peanut",
    ),
    (
        re.compile(
            r"\b(?:no|without|avoid|allergic to|allergy to|free of|bina)\s+(?:any\s+)?"
            r"(?:tree[- ]?nuts?|nuts|almonds?|cashews?|kaju|badam|dry\s+fruits?)\b|"
            r"\b(?:tree[- ]?nuts?|nuts|almonds?|cashews?|kaju|badam|dry\s+fruits?)\s+"
            r"(?:nahi|nahin|mat|ke\s+bina)\b|"
            r"\bnut[- ]free\b",
            re.IGNORECASE,
        ),
        "tree_nut",
    ),
    (
        re.compile(
            r"\b(?:no|without|avoid|allergic to|allergy to|free of|bina)\s+(?:any\s+)?"
            r"(?:dairy|milk|lactose|doodh|dudh|ghee|butter|cheese|dahi)\b|"
            r"\b(?:dairy|milk|lactose|doodh|dudh|ghee|butter|cheese|dahi)\s+"
            r"(?:nahi|nahin|mat|ke\s+bina)\b|"
            r"\bdairy[- ]free\b|\blactose[- ]free\b",
            re.IGNORECASE,
        ),
        "dairy",
    ),
    (
        re.compile(
            r"\b(?:no|without|avoid|allergic to|allergy to|free of|bina)\s+(?:any\s+)?"
            r"(?:eggs?|anda|ande)\b|"
            r"\b(?:eggs?|anda|ande)\s+(?:nahi|nahin|mat|ke\s+bina)\b|"
            r"\begg[- ]free\b|\beggless\b",
            re.IGNORECASE,
        ),
        "egg",
    ),
    (
        re.compile(
            r"\b(?:no|without|avoid|allergic to|allergy to|free of|bina)\s+(?:any\s+)?"
            r"(?:gluten|wheat|maida|gehu)\b|"
            r"\b(?:gluten|wheat|maida|gehu)\s+(?:nahi|nahin|mat|ke\s+bina)\b|"
            r"\bgluten[- ]free\b",
            re.IGNORECASE,
        ),
        "gluten",
    ),
    (
        re.compile(
            r"\b(?:no|without|avoid|allergic to|allergy to|free of|bina)\s+(?:any\s+)?"
            r"(?:shellfish|prawns?|shrimps?|crabs?|jhinga)\b|"
            r"\b(?:shellfish|prawns?|shrimps?|crabs?|jhinga)\s+(?:nahi|nahin|mat|ke\s+bina)\b|"
            r"\bshellfish[- ]free\b",
            re.IGNORECASE,
        ),
        "shellfish",
    ),
    (
        re.compile(
            r"\b(?:no|without|avoid|allergic to|allergy to|free of|bina)\s+(?:any\s+)?"
            r"(?:soy|soya|soybeans?)\b|"
            r"\b(?:soy|soya|soybeans?)\s+(?:nahi|nahin|mat|ke\s+bina)\b|"
            r"\bsoy[- ]free\b",
            re.IGNORECASE,
        ),
        "soy",
    ),
]

_BUDGET_PATTERN = re.compile(
    r"(?:\b(?:under|below|within|max(?:imum)?|up to|upto|budget(?:\s+of)?)\s*"
    r"(?:rs\.?|inr|₹)?\s*(\d{2,5}))\b(?!\s*(?:min|mins|minutes|km|hrs|hours))"
    r"|(?:(?:rs\.?|inr|₹)\s*)?\b(\d{2,5})\s*(?:rs\.?|rupaye|rupees|inr)?\s*"
    r"(?:ke\s+andar|tak|se\s+kam|mein|me)\b",
    re.IGNORECASE,
)

_ETA_PATTERN = re.compile(
    r"(?:\b(?:in|within|under)\s+(\d{1,2})\s*(?:min|mins|minutes?)\b)"
    r"|(?:\b(\d{1,2})\s*(?:min|mins|minutes?)\s*(?:ke\s+andar|mein|me|tak)\b)",
    re.IGNORECASE,
)

_MILD_SPICE_RE = re.compile(
    r"\b(?:less\s+spicy|not\s+spicy|mild|kam\s+teekha|kam\s+tikha|"
    r"teekha\s+nahi|tikha\s+nahi|halka|bina\s+mirchi)\b",
    re.IGNORECASE,
)
_HIGH_SPICE_RE = re.compile(
    r"\b(?:spicy|teekha|tikha|chatpata|masaledar|mirchi\s+wala)\b",
    re.IGNORECASE,
)


_UNTRACKED_ALLERGEN_DIRECT_RE = re.compile(
    r"\b(?:no|without|avoid|allergic\s+to|allergy\s+to|allergies\s+to|free\s+of|bina)\s+"
    r"(?:any\s+)?"
    r"(sesame(?:\s+seeds?)?|til|mustard(?:\s+seeds?)?|sarson|celery|lupin|"
    r"molluscs?|mollusks?|sulfites?|sulphites?|fish|coconut|corn|maize|kiwi|"
    r"avocado|strawberr(?:y|ies)|banana|latex|msg|fenugreek|methi|poppy\s+seeds?)\b",
    re.IGNORECASE,
)

_EXPLICIT_ALLERGY_PHRASE_RE = re.compile(
    r"\b(?:allergic\s+to|allergy\s+to|allergies\s+to)\s+"
    r"([a-z][a-z\s,&/-]{1,40}?)"
    r"(?=[.,;!?]|\s+\b(?:please|order|get|find|show|suggest|recommend|want|need|"
    r"under|below|within|for|in|that|which|so|but|i\s+am|i'm|veg|jain|nonveg)\b|$)",
    re.IGNORECASE,
)

_HAVE_ALLERGY_RE = re.compile(
    r"\b(?:have|got)\s+(?:a\s+|an\s+)?(?:severe\s+|mild\s+)?([a-z][a-z-]{2,24})\s+allerg(?:y|ies)\b",
    re.IGNORECASE,
)

_HYPHEN_FREE_RE = re.compile(r"\b([a-z]{3,20})-free\b", re.IGNORECASE)

_NON_ALLERGEN_FREE_TERMS = frozenset(
    {
        "sugar",
        "oil",
        "fat",
        "carb",
        "calorie",
        "spice",
        "onion",
        "garlic",
        "meat",
        "guilt",
        "hassle",
        "stress",
        "worry",
        "paneer",
        "delivery",
        "fee",
        "cost",
        "risk",
        "error",
        "bug",
        "hands",
        "smoke",
        "alcohol",
        "caffeine",
        "sodium",
        "salt",
        "cholesterol",
        "preservative",
        "trans",
        "zero",
        "toll",
        "duty",
        "tax",
        "rent",
        "free",
    }
)

_ALLERGEN_STOPWORDS = frozenset(
    {
        "any",
        "all",
        "the",
        "my",
        "a",
        "an",
        "severe",
        "mild",
        "food",
        "foods",
        "dish",
        "dishes",
        "items",
        "ingredients",
        "stuff",
        "things",
        "it",
        "them",
        "that",
        "this",
        "some",
        "something",
        "anything",
    }
)


def _extract_additional_allergens(text: str) -> list[str]:
    """Extract both known and untracked allergens stated in allergy/<x>-free/avoid phrases."""
    candidates: list[str] = []

    for m in _UNTRACKED_ALLERGEN_DIRECT_RE.finditer(text):
        candidates.append(m.group(1))

    for m in _EXPLICIT_ALLERGY_PHRASE_RE.finditer(text):
        raw_chunk = m.group(1)
        for part in re.split(r",|\band\b|\bor\b|&|/", raw_chunk, flags=re.IGNORECASE):
            cleaned = part.strip(" .!?;:-").lower()
            tokens = [tok for tok in cleaned.split() if tok not in _ALLERGEN_STOPWORDS]
            if 1 <= len(tokens) <= 2:
                candidates.append(" ".join(tokens))

    for m in _HAVE_ALLERGY_RE.finditer(text):
        term = m.group(1).strip().lower()
        if term not in _ALLERGEN_STOPWORDS:
            candidates.append(term)

    for m in _HYPHEN_FREE_RE.finditer(text):
        term = m.group(1).strip().lower()
        if term not in _NON_ALLERGEN_FREE_TERMS and term not in _ALLERGEN_STOPWORDS:
            candidates.append(term)

    normalized: list[str] = []
    for raw in candidates:
        canon = canonicalize_allergen(raw)
        if (
            canon
            and canon not in _ALLERGEN_STOPWORDS
            and (canon in DATASET_ALLERGENS or canon not in _NON_ALLERGEN_FREE_TERMS)
        ):
            normalized.append(canon)
    return normalized


@dataclass(frozen=True)
class ExtractedRestrictions:
    diet_override: DietType | None = None
    extra_allergens: list[str] = ()  # type: ignore[assignment]
    unsupported_allergens: list[str] = ()  # type: ignore[assignment]
    max_budget: int | None = None
    spice_min: int | None = None
    spice_max: int | None = None
    max_eta_minutes: int | None = None


def extract_chat_restrictions(text: str) -> ExtractedRestrictions:
    """Deterministically extract diet, allergen, budget, spice, and ETA limits (English + Hinglish)."""
    lower = text.lower()
    diet: DietType | None = None

    if re.search(r"\bjain\b|\bbina\s+pyaz\s+(?:lehsun|lahsun)\b|\bno\s+onion\s+garlic\b", lower):
        diet = tighten_diet(diet, "jain")
    elif re.search(
        r"\b(?:i(?:'m| am)\s+veg(?:etarian)?|"
        r"veg(?:etarian)?\s+(?:only|today|dinner|lunch|food|meal|khana|hi|chahiye)|"
        r"pure\s+veg|strictly\s+veg|shakahari|sirf\s+veg|main\s+veg\s+(?:hoon|hu)|aaj\s+veg|"
        r"non[- ]?veg\s+(?:nahi|nahin|mat))\b",
        lower,
    ):
        diet = tighten_diet(diet, "veg")
    elif re.search(r"\beggetarian\b", lower):
        diet = tighten_diet(diet, "eggetarian")

    found_allergens: list[str] = []
    for pattern, canonical in _ALLERGEN_TRIGGERS:
        if pattern.search(text):
            found_allergens.append(canonical)
    found_allergens.extend(_extract_additional_allergens(text))

    canonical_allergens = canonicalize_allergens(found_allergens)
    unsupported_allergens = find_unsupported_allergens(canonical_allergens)

    budgets: list[int] = []
    for m in _BUDGET_PATTERN.finditer(text):
        raw_num = m.group(1) or m.group(2)
        if raw_num and int(raw_num) >= 50:
            budgets.append(int(raw_num))
    max_budget = min(budgets) if budgets else None

    etas: list[int] = []
    for m in _ETA_PATTERN.finditer(text):
        raw_eta = m.group(1) or m.group(2)
        if raw_eta and 5 <= int(raw_eta) <= 90:
            etas.append(int(raw_eta))
    max_eta_minutes = min(etas) if etas else None

    spice_min: int | None = None
    spice_max: int | None = None
    if _MILD_SPICE_RE.search(text):
        spice_max = 2
    elif _HIGH_SPICE_RE.search(text):
        spice_min = 3

    return ExtractedRestrictions(
        diet_override=diet,
        extra_allergens=canonical_allergens,
        unsupported_allergens=unsupported_allergens,
        max_budget=max_budget,
        spice_min=spice_min,
        spice_max=spice_max,
        max_eta_minutes=max_eta_minutes,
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


def is_explicit_rejection(text: str) -> bool:
    """Code-level check: returns True if user explicitly declines ('no', 'nahi', 'mat karo', etc.)."""
    cleaned = text.strip().lower()
    if not cleaned or "?" in cleaned or len(cleaned) > 120:
        return False
    return any(re.search(pat, cleaned) for pat in _REJECTION_PATTERNS)


def is_budget_override_confirmation(text: str) -> bool:
    """Returns True if user explicitly agrees to exceed their profile default budget."""
    if is_explicit_rejection(text):
        return False
    if is_explicit_confirmation(text):
        return True
    cleaned = text.strip().lower()
    if "?" in cleaned:
        return False
    for bad in (
        "no",
        "don't",
        "dont",
        "nahi",
        "nahin",
        "mat",
        "rehne do",
        "cancel",
        "stop",
        "keep under",
    ):
        if re.search(rf"\b{re.escape(bad)}\b", cleaned):
            return False
    return bool(
        re.search(
            r"\b(?:override|exceed|go over|ignore budget|that(?:'s| is) fine|fine by me|"
            r"ok(?:ay)?\s+with\s+that|approve|chalega|theek\s+hai|thik\s+hai)\b",
            cleaned,
        )
    )


_OPTION_SELECTION_PATTERNS = (
    r"^\s*#?\s*[1-9]\s*[.)]?\s*$",
    r"\b(?:option|choice|number|no\.?|#)\s*[1-9]\b",
    r"\b(?:the\s+)?(?:first|1st|second|2nd|third|3rd|fourth|4th)\s*(?:one|option|dish|choice)?\b",
    r"\b(?:pick|choose|want|get|go\s+with|take|add|order|replace\s+with)\s+#?[1-9]\b",
)

_CART_REPLACE_NEGATIONS = (
    "don't replace",
    "dont replace",
    "do not replace",
    "don't clear",
    "dont clear",
    "do not clear",
    "keep my cart",
    "keep the cart",
    "keep current cart",
    "keep it",
    "no replace",
    "cart mat badlo",
    "cart rehne do",
    "nahi badalna",
    "cancel",
)

_CART_REPLACE_PATTERNS = (
    r"\breplace(?:\s+(?:the\s+|my\s+)?cart|\s+it|\s+them|\s+with)?\b",
    r"\bclear\s+(?:the\s+|my\s+)?cart\b",
    r"\bempty\s+(?:the\s+|my\s+)?cart\b",
    (
        r"\b(?:start\s+fresh|fresh\s+cart|new\s+cart|overwrite(?:\s+the\s+cart)?|"
        r"discard(?:\s+(?:the\s+|my\s+)?cart)?)\b"
    ),
    r"\bswitch\s+(?:restaurants?|cart|to)\b",
    r"\bswap\s+(?:the\s+|my\s+)?cart\b",
    r"\binstead\s+of\s+(?:the\s+|my\s+)?cart\b",
    r"\b(?:cart\s+badal\s*do|cart\s+hata\s*do|naya\s+cart)\b",
)


_ORDINAL_TO_INDEX: dict[str, int] = {
    "first": 1,
    "1st": 1,
    "pehla": 1,
    "pehle": 1,
    "second": 2,
    "2nd": 2,
    "dusra": 2,
    "doosra": 2,
    "third": 3,
    "3rd": 3,
    "teesra": 3,
    "tisra": 3,
    "fourth": 4,
    "4th": 4,
    "fifth": 5,
    "5th": 5,
}


def parse_option_index(text: str) -> int | None:
    """Return 1-based option index if user picked a numbered/ordinal suggestion, else None."""
    cleaned = text.strip().lower()
    if not cleaned or "?" in cleaned:
        return None
    for pat in (
        r"^\s*#?\s*([1-9])\s*[.)]?\s*$",
        r"\b(?:option|choice|number|no\.?|#)\s*([1-9])\b",
        r"\b([1-9])\s*(?:number|wala|waala)\b",
        (
            r"\b(?:pick|choose|want|get|go\s+with|take|add|order|mangwa\s*do|le\s*lo|"
            r"replace(?:\s+(?:the\s+|my\s+)?cart)?\s+with)\s+#?([1-9])\b"
        ),
        r"^\s*#?([1-9])\s*[,;:\-]\s*(?:replace|add|please)\b",
    ):
        m = re.search(pat, cleaned)
        if m:
            return int(m.group(1))
    m_ord = re.search(
        r"\b(?:the\s+)?(first|1st|pehla|pehle|second|2nd|dusra|doosra|third|3rd|teesra|tisra|"
        r"fourth|4th|fifth|5th)(?:\s*(?:one|option|dish|choice|wala|waala))?\b",
        cleaned,
    )
    if m_ord:
        return _ORDINAL_TO_INDEX.get(m_ord.group(1))
    return None


def is_option_selection(text: str) -> bool:
    """Return True if the user picked a numbered/ordinal suggestion (e.g. '1', 'the second one')."""
    if parse_option_index(text) is not None:
        return True
    cleaned = text.strip().lower()
    if not cleaned or "?" in cleaned:
        return False
    return any(re.search(pat, cleaned) for pat in _OPTION_SELECTION_PATTERNS)


def is_cart_replace_confirmation(text: str) -> bool:
    """Returns True ONLY when the user explicitly chooses to replace/clear their existing cart.

    A bare 'yes' returns False so an ambiguous 'yes' never silently wipes the cart.
    """
    cleaned = text.strip().lower()
    if not cleaned or "?" in cleaned:
        return False
    for bad in _CART_REPLACE_NEGATIONS:
        if re.search(rf"\b{re.escape(bad)}\b", cleaned):
            return False
    return any(re.search(pat, cleaned) for pat in _CART_REPLACE_PATTERNS)


_FOLLOWUP_SUGGEST_PATTERNS = (
    (
        r"^(?:yes,?\s*)?(?:please\s+)?suggest\s+(?:it|them|one|some|options?|dishes?|me\s+some)"
        r"(?:\s+(?:from\s+(?:it|there|them)|options?|dishes?|please))?[.!?]*$"
    ),
    (
        r"^(?:yes,?\s*)?(?:please\s+)?show\s+(?:it|them|me|the\s+menu|menu|dishes?|options?)"
        r"(?:\s+(?:please))?[.!?]*$"
    ),
    r"^(?:yes,?\s*)?(?:see|check|open|get)\s+(?:the\s+)?menu(?:\s+please)?[.!?]*$",
    r"^what\s+(?:do\s+they|does\s+it)\s+have\b",
    r"^what(?:'s|s|\s+is)\s+on\s+(?:the\s+)?menu\b",
    r"^(?:go\s+ahead\s+and\s+)?suggest(?:\s+from\s+(?:it|there|them))?[.!?]*$",
)


def is_followup_suggest_request(text: str) -> bool:
    """Return True when the user asks to see dishes from a previous search (e.g. 'suggest it').

    Returns False whenever the user states a new meal category (e.g. 'snacks', 'lunch'),
    names a dish, or adds new search filters so a fresh search replaces the earlier intent.
    """
    cleaned = text.strip().lower()
    if not cleaned or len(cleaned) > 80:
        return False
    if detect_requested_meal_category(cleaned) is not None:
        return False
    if extract_requested_dish_keyword(cleaned) is not None:
        return False
    return any(re.search(pat, cleaned) for pat in _FOLLOWUP_SUGGEST_PATTERNS)
