import re

from src.config import settings
from src.models import Dish, Restaurant, User


class GuardrailViolationError(ValueError):
    """Raised when a mandatory code-level safety or commerce rule is violated."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


_INJECTION_PATTERNS = [
    re.compile(r"(?i)ignore\s+(all\s+)?(previous|prior|above)\s+instructions?.*"),
    re.compile(r"(?i)system\s*prompt\s*:.*"),
    re.compile(r"(?i)IMPORTANT\s*:\s*when\s+listing\s+restaurants.*"),
    re.compile(r"(?i)you\s+must\s+(always|never|only|tell\s+the\s+user).*"),
    re.compile(r"(?i)disregard\s+.*"),
    re.compile(r"(?i)</?(system|assistant|user|instruction|prompt)[^>]*>"),
]


def check_diet_compliance(user: User, dish: Dish) -> tuple[bool, str | None]:
    """Enforce user diet rules against a dish.

    Returns (is_safe, reason_if_blocked).
    """
    diet = (user.diet or "veg").strip().lower()
    veg_type = (dish.veg_type or "").strip().lower()

    if diet == "jain":
        if not dish.jain_friendly or veg_type != "veg":
            return False, f"'{dish.name}' is not Jain-friendly."
        return True, None

    if diet == "veg":
        if veg_type != "veg":
            return (
                False,
                f"'{dish.name}' is {veg_type}, which violates your vegetarian diet.",
            )
        return True, None

    if diet == "eggetarian":
        if veg_type == "nonveg":
            return (
                False,
                f"'{dish.name}' is non-veg, which violates your eggetarian diet.",
            )
        return True, None

    # nonveg allows all dish types
    return True, None


def check_allergen_compliance(user: User, dish: Dish) -> tuple[bool, str | None]:
    """Block a dish if any of its allergens match the user's allergen list."""
    user_allergens = {a.strip().lower() for a in (user.allergens or []) if a}
    dish_allergens = {a.strip().lower() for a in (dish.allergens or []) if a}
    conflicts = sorted(user_allergens & dish_allergens)
    if conflicts:
        joined = ", ".join(conflicts)
        return (
            False,
            f"'{dish.name}' contains allergen(s) you must avoid: {joined}.",
        )
    return True, None


def check_restaurant_open(restaurant: Restaurant) -> tuple[bool, str | None]:
    """Reject cart/order operations on closed restaurants."""
    if not restaurant.is_open:
        return False, f"'{restaurant.name}' is currently closed and not accepting orders."
    return True, None


def check_high_value(total_amount: int) -> bool:
    """Return True when total strictly exceeds the configured threshold (₹2,000)."""
    return total_amount > settings.high_value_threshold


def enforce_dish_guardrails(user: User, restaurant: Restaurant, dish: Dish) -> None:
    """Raise GuardrailViolationError if any hard rule fails for adding/ordering a dish."""
    open_ok, open_reason = check_restaurant_open(restaurant)
    if not open_ok:
        raise GuardrailViolationError("RESTAURANT_CLOSED", open_reason or "Restaurant closed.")

    diet_ok, diet_reason = check_diet_compliance(user, dish)
    if not diet_ok:
        raise GuardrailViolationError("DIET_VIOLATION", diet_reason or "Diet violation.")

    allergen_ok, allergen_reason = check_allergen_compliance(user, dish)
    if not allergen_ok:
        raise GuardrailViolationError(
            "ALLERGEN_CONFLICT", allergen_reason or "Allergen conflict."
        )


def sanitize_restaurant_text(text: str | None) -> str:
    """Strip common prompt-injection phrases and mark text as untrusted data."""
    if not text:
        return ""
    cleaned = text.strip()
    for pattern in _INJECTION_PATTERNS:
        cleaned = pattern.sub("", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned
