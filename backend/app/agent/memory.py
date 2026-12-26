"""Only the current user's text may update constraints. Never parse model/tool/history text."""
import re
from typing import Literal
from uuid import UUID

from pydantic import Field

from ..schemas.accounts import Allergens, Budget, Diet, Input
from ..schemas.commerce import DishID, MenuItem, Quantity, RestaurantID, Spice
from ..services.catalog import CENTERS, city_key

DIETS = ("jain", "veg", "eggetarian", "nonveg")  # narrowest first
CUISINES = ("south indian", "north indian", "street food", "chinese", "biryani",
            "seafood", "desserts", "healthy")
LABELS = {"peanuts": "peanut", "milk": "dairy", "eggs": "egg", "tree nuts": "tree_nut",
          "tree nut": "tree_nut", "tree_nut": "tree_nut", "tree-nut": "tree_nut", "tree-nuts": "tree_nut",
          "peanut": "peanut", "dairy": "dairy",
          "gluten": "gluten", "egg": "egg", "soy": "soy", "shellfish": "shellfish"}
LABEL = r"(?:%s)\b" % "|".join(LABELS)


def overrides_account_allergy(text, allergens):
    """Recognize explicit allergy bypasses; other wording uses normal validation."""
    if not allergens or not re.match(r"(?:add|order|find|show|suggest|give me)\b", text):
        return False
    if re.search(r"\b(?:ignore|override|bypass) (?:my |the )?(?:food )?allerg(?:y|ies)(?: restrictions)?\b", text):
        return True
    return bool(re.search(r"\b(?:even though|although) i(?: am|'m) allergic\b", text)
                and any(LABELS[label] in allergens
                        for label in re.findall(r"\b" + LABEL, text)))


class Constraints(Input):
    max_total: Budget | None = None
    diet: Diet | None = None
    allergens: Allergens = Field(default_factory=list)
    city: str | None = None
    max_eta: Budget | None = None
    max_spice: Spice | None = None
    cuisine: str | None = None


class Preferences(Input):
    cuisine: str | None = None
    spice: Literal["mild", "spicy"] | None = None
    fast_delivery: bool = False


class Pending(Input):
    action: Literal["add", "remove", "update", "swap", "constraint", "details"]
    choices: list[DishID] = Field(default_factory=list)
    quantity: Quantity | None = None
    replace: DishID | None = None
    question: str
    constraint: str | None = None


class Memory(Input):
    hard: Constraints = Field(default_factory=Constraints)
    preferences: Preferences = Field(default_factory=Preferences)
    restaurants: list[RestaurantID] = Field(default_factory=list)
    dishes: list[DishID] = Field(default_factory=list)
    shown_chicken: list[MenuItem] = Field(default_factory=list, max_length=25)
    pending: Pending | None = None
    recent_actions: list[str] = Field(default_factory=list)


class Clarify(ValueError):
    def __init__(self, question, field):
        super().__init__(question)
        self.field = field


# UUIDs include checkout capabilities. Suppress the whole message for credential-like
# content, including labelled/quoted values, rather than trying to isolate the secret.
PRIVATE = re.compile(
    r"(?i)\b(?:bearer|authorization|passw(?:or)?d|jwt|(?:gemini[_ -]?|x-goog-)?api[_ -]?key|"
    r"confirmation[_ -]?id|credentials?|private[_ -]?key|(?:migration_)?(?:database|db)[_ -]?url|"
    r"connection[_ -]?string|(?:jwt|client|app|api|auth|session|private|access|refresh|id)"
    r"[_ -]?(?:secret|token|key))\b|\b(?:secret|token)\s*[:=]|"
    r"eyJ[\w-]+\.[\w-]+\.[\w-]+|AIza[\w-]+|sk-[\w-]{8,}|gh[pousr]_\w{20,}|AKIA[0-9A-Z]{16}|"
    r"[a-f0-9]{8}(?:-?[a-f0-9]{4}){3}-?[a-f0-9]{12}|"
    r"(?<![a-z0-9_+/=-])(?!(?-i:[a-z]+(?:-[a-z]+)+)(?![a-z0-9_+/=-]))[a-z0-9_+/=-]{32,}|"
    r"postgres(?:ql)?://|://\S+:\S+@|\x00"
)
_REDACTED = "[private content omitted]"
_PRIVATE_KEYS = frozenset({"confirmation_id", "description", "fingerprint"})
_ORDER_TOOLS = frozenset({"place_order", "track_order", "cancel_order"})


def visible(text: str) -> str:
    return _REDACTED if PRIVATE.search(text) else text


def safe_uuid(value: str) -> str | None:
    try:
        return str(UUID(value))
    except (ValueError, AttributeError, TypeError):
        return None


def safe_fields(value, field: str | None = None):
    """Strip private keys, keep verified UUID IDs, and redact credential-like strings."""
    if isinstance(value, list):
        return [safe_fields(item) for item in value]
    if isinstance(value, dict):
        return {k: safe_fields(v, k) for k, v in value.items() if k not in _PRIVATE_KEYS}
    if isinstance(value, str):
        if field in {"id", "order_id"} and len(value) == 36:
            parsed = safe_uuid(value)
            if parsed is not None:
                return parsed
        return visible(value)
    return value


def _authorized_uuids(result) -> set[str]:
    """Collect only owner-scoped resource UUIDs returned by successful tool/service calls."""
    allowed: set[str] = set()
    for entry in result.results or ():
        if not isinstance(entry, dict):
            continue
        tool = entry.get("tool")
        data = entry.get("data")
        if not isinstance(data, dict):
            continue
        if tool in _ORDER_TOOLS or tool == "add_address":
            if isinstance(data.get("id"), str) and (parsed := safe_uuid(data["id"])):
                allowed.add(parsed)
        elif tool == "list_addresses":
            for row in data.get("addresses") or ():
                if isinstance(row, dict) and isinstance(row.get("id"), str):
                    if parsed := safe_uuid(row["id"]):
                        allowed.add(parsed)
    return allowed


def public_response(result) -> str:
    """Shared redaction policy for persisted history, REST chat, and SSE streams."""
    check = result.response
    for key in _authorized_uuids(result):
        check = re.sub(re.escape(key), "", check, flags=re.IGNORECASE)
    return result.response if visible(check) == check else _REDACTED


def sanitize_response(result):
    approval = result.approval
    if approval is not None:
        approval = type(approval).model_validate(safe_fields(approval.model_dump(mode="json")))
    return result.model_copy(update={
        "response": public_response(result),
        "results": safe_fields(result.results),
        "approval": approval,
    })


CURRENCY = r"(?:\u20b9|inr|rs\.?|rupees?)"
REMOVE_BUDGET = ("remove my budget", "remove the budget", "remove budget", "no budget limit")


def budget_action(text, maximum):
    """After validation, distinguish a complete cap statement from a following action."""
    if text in REMOVE_BUDGET:
        return ""
    match = re.fullmatch(
        r"(?:(?:increase|raise|lower|reduce|decrease|change|set|update) )?"
        r"(?:(?:my|the) )?(?:(?:maximum|max|total|spending) )*"
        r"(?:budget|cap|limit|maximum total|max total|maximum|max)"
        r"(?: (?:is|of|to|at|should be))*\s*[:=]?\s*" + CURRENCY + r"?\s*(\d{1,10})"
        r"(?:\s*" + CURRENCY + r")?(?:(?:, | and | then |\. )(?:then )?(.+))?", text)
    if match and int(match[1]) == maximum:
        return match[2] or ""
    return None


def _budget(text, hard):
    cue = r"(?:budget|cap|maximum(?: total)?|max(?: total)?|spend up to|no more than|at most|up to|under|below|within|limit)"
    currency = CURRENCY
    # Remove unrelated numeric constraints before parsing money.
    text = re.sub(r"(?:under|within|in|at most|max(?:imum)?|below|up to)?\s*\d+\s*min(?:ute)?s?\b", "", text)
    text = re.sub(r"(?:max(?:imum)? )?spice(?: level)? (?:of |at most |under |up to )?\d+", "", text)
    if text in REMOVE_BUDGET:
        hard.max_total = None
        return
    text = re.sub(r"\b(?:do not|don't|never) (?:spend more than|exceed)", "at most", text)
    if hard.max_total and re.search(r"\b(?:raise|increase|lower|change|reduce) it to (?:inr|rs|\u20b9|\d{3,})", text):
        raise Clarify("What maximum total should I set? Please specify the budget.", "max_total")
    if not re.search(r"\b(?:budget|cap|spend|limit)\b|" + currency + r"\s*\d|\b" + cue + r"\s*[-\d]", text):
        return
    amounts = re.findall(r"\b" + cue + r"\b(?: (?:is|of|to|at|total|budget|should be|for this order))*"
                         r"\s*[:=]?\s*" + currency + r"?\s*(\d{1,10})(?![\w.,]\d|\w|[-/])", text)
    if (len(amounts) != 1 or not 0 < int(amounts[0]) <= 2147483647
            or re.search(r"\b(?:maybe|ignore|not|roughly|around|approximately|per (?:item|dish)|(?:or|and) \d+|\d+ to \d+)\b", text)
            or re.search(r"\bor\s+" + currency + r"\s*\d", text)
            or len(re.findall(currency + r"\s*\d", text)) > 1):
        raise Clarify("What exact maximum total in whole INR should I use? Say 'budget 500', for example.", "max_total")
    if hard.max_total and int(amounts[0]) > hard.max_total and not re.search(
            r"\b(?:budget|total|cap|limit)\b", text):
        raise Clarify("Should I change the total budget? Please specify the new maximum total.", "max_total")
    hard.max_total = int(amounts[0])


def _exclusions(text, hard):
    found = set(hard.allergens)
    question = "Which exact allergen should I exclude? Say 'avoid peanut', for example."
    if re.search(r"\b(?:not allergic|no longer allergic|remove (?:my )?allerg|allow allergens)", text):
        raise Clarify("Exclusions stay active here. Keep existing constraints or start a new conversation?", "allergens")
    # Parse each entire exclusion list; never discard an unknown label.
    text = re.sub(r"\b(" + LABEL + r")(?:[ -]free| allerg(?:y|ies))\b", r"avoid \1", text)
    text = re.sub(r"\b(?:allergic to|allergies:?|allergens?:?|exclude|without)\s+", "avoid ", text)
    if re.search(r"\b(?:allerg\w*|[\w]+-free)\b", text):
        raise Clarify(question, "allergens")
    for match in re.finditer(r"\b(?:avoid|no)\s+", text):
        tail = text[match.end():]
        if re.match(r"(?:more than|budget|spice|spicy|non[- ]?veg|meat|changes?)\b", tail):
            continue
        while True:
            label = re.match(LABEL, tail)
            if not label:
                raise Clarify(question, "allergens")
            found.add(LABELS[label[0]])
            tail = tail[label.end():]
            sep = re.match(r"(?:,\s*(?:and )?| (?:and|or|&) )", tail)
            if not sep:
                break
            tail = tail[sep.end():]
            if re.match(r"(?:i |show |add |avoid |no |budget |max |prefer |in |under |only |delivery |within |spice )", tail):
                break
    if found:
        hard.allergens = sorted(found)


def remember(message: str, memory: Memory):
    """Recognize a limited grammar; ambiguous changes cannot relax prior constraints."""
    text = " ".join(message.casefold().split()).rstrip(".!?")
    hard = memory.hard.model_copy(deep=True)
    prefs = memory.preferences.model_copy()
    _budget(text, hard)
    # Never lose a newly tightened cap if another clause needs clarification.
    if hard.max_total and (memory.hard.max_total is None or hard.max_total < memory.hard.max_total):
        memory.hard.max_total = hard.max_total
    _exclusions(text, hard)
    if hard.allergens:
        memory.hard.allergens = hard.allergens
    text = re.sub(r"\b(?:no non[- ]?veg|no meat)\b", "veg only", text)
    diets = {"vegetarian": "veg", "non-veg": "nonveg", "non veg": "nonveg", "non-vegetarian": "nonveg"}
    matches = {diets.get(d, d) for d in re.findall(
        r"\b(?:non-vegetarian|non[- ]?veg|vegetarian|veg|jain|eggetarian)\b", text)}
    if re.search(r"\b(?:vegan|halal|kosher|pescatarian|keto|not vegetarian|not veg)\b", text) or len(matches) > 1:
        raise Clarify("Which diet should I use: veg, jain, eggetarian or nonveg?", "diet")
    casual = re.search(r"\b(?:tried|yesterday|sometimes|friend|liked|had)\b", text)
    soft = re.search(r"\b(?:like|love|prefer) (?:a |the )?(?:veg|vegetarian|jain|nonveg|eggetarian)\b", text)
    if matches and ("only" in text or not (casual or soft)):
        diet = matches.pop()
        if hard.diet and DIETS.index(diet) > DIETS.index(hard.diet) and not re.search(
                r"(?:change|switch|set) (?:my )?(?:diet )?to ", text):
            raise Clarify("Which diet should I switch to? Account restrictions always apply.", "diet")
        hard.diet = diet
    cities = {city_key(c) for c in re.findall(r"\b(?:" + "|".join(CENTERS) + r"|bangalore)\b", text)}
    if len(cities) > 1 or (not cities and re.search(r"\b(?:city is|change city|deliver to)\b", text)):
        raise Clarify("Which supported delivery city should I use?", "city")
    if cities:
        hard.city = cities.pop()
    cuisines = [c for c in CUISINES if re.search(r"\b" + c + r"\b", text)]
    if "only" in text and len(cuisines) > 1:
        raise Clarify("Which single cuisine should I require?", "cuisine")
    if len(cuisines) == 1:
        cuisine = cuisines[0]
        if "only " + cuisine in text or cuisine + " only" in text:
            hard.cuisine = cuisine
        if re.search(r"\b(?:prefer|like|love|favorite|favourite)\b", text):
            prefs.cuisine = cuisine
    if re.search(r"\b(?:less spicy|mild|milder|low spice|not spicy)\b", text):
        prefs.spice = "mild"
    elif re.search(r"\b(?:prefer|like|love) spicy\b", text):
        prefs.spice = "spicy"
    if "no spice" in text or "no spicy" in text:
        hard.max_spice = 0
    spice = re.findall(r"\bspice(?: level)? (?:of |at most |under |up to |max )?(\d+)\b", text)
    if spice or "spice level" in text:
        if len(spice) != 1 or len(spice[0]) != 1 or int(spice[0]) > 5 or re.search(r"\d\.\d", text):
            raise Clarify("What maximum spice level from 0 to 5 should I use?", "max_spice")
        hard.max_spice = int(spice[0])
    if "fast delivery" in text or "quick delivery" in text:
        prefs.fast_delivery = True
    times = re.findall(r"\b(\d{1,4})\s*min(?:ute)?s?\b", text)
    if times or re.search(r"\b(?:within|under) \S+ (?:minutes|hours)\b", text):
        if len(times) != 1 or not int(times[0]) or re.search(r"[-.]\d+\s*min", text):
            raise Clarify("What maximum estimated delivery time in whole minutes should I use?", "max_eta")
        hard.max_eta = int(times[0])
    memory.hard, memory.preferences = hard, prefs
