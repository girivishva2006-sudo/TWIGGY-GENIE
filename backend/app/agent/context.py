"""Resolve common follow-ups against verified references, never model prose."""
import json
import re

from sqlalchemy import select

from ..models.commerce import Dish, Restaurant
from ..schemas.commerce import Filters
from ..services import catalog
from .memory import CURRENCY, LABEL, Pending, budget_action, visible
from .policy import Policy
from .provider import Call
from .preferences import recommend_usual

NUMBERS = "zero one two three four five six seven eight nine ten".split()

CART_READ = re.compile(
    r"(?:show(?: me)? |view |display |see |what(?:'s| is) in )(?:my |the )?cart"
    r"|(?:what(?:'s| is) )?(?:my |the )?(?:cart )?total(?: now)?"
)

# Only route a complete, supported food request. remember() has already validated
# the hard constraints; don't silently discard unrecognized qualifiers.
_CITY = "|".join((*catalog.CENTERS, "bangalore"))
_FOOD = r"(?:vegetarian|veg|jain|eggetarian|egg(?:[- ]based)?|chicken)"
_SPICE = r"(?:spicy|mild|not spicy|non[- ]?spicy)"
_FILTER = (
    rf"(?:in (?:{_CITY})|(?:under|below|within|at most|up to|max|budget) {CURRENCY}?\s*\d+(?: min(?:ute)?s?)?"
    rf"|(?:without|avoid|exclude|no) {LABEL}(?:(?:, | and ){LABEL})*"
    rf"|{LABEL}[- ]free|(?:{_FOOD}|{_SPICE})(?: only)?|spice level \d)"
)
_QUERY = re.compile(
    rf"(?:(?:{_SPICE} )?{_FOOD}(?: only)?(?: (?:dishes|food|meals|options|items))?|{_SPICE} dishes)"
    rf"(?:(?:, | and | ){_FILTER})*"
)


def _menu_target(text):
    match = re.fullmatch(
        r"(?:show(?: me)? |display |view |get |see |can i see )?"
        r"(?:the )?menu (?:(?:of|for|at|from) |(?=r\d{3}\b))(.+)", text)
    if match:
        parts = re.split(r",\s*| (?:with |(?=under |below |without |within |in |up to |at most |spice level ))",
                         match[1], maxsplit=1)
        return parts[0], parts[1].removeprefix("with ") if len(parts) > 1 else ""
    if match := re.fullmatch(r"(?:find|show(?: me)?|list) (.+?) (?:at|from) (r\d{3})\b(.*)", text):
        return match[2], match[1] + match[3]


def prompt(policy: Policy, messages, dishes):
    # Don't reintroduce saved street addresses from previous server-rendered previews.
    def excerpt(m):
        text = m.content.split("Preview only:", 1)[0] if m.role == "assistant" else m.content
        return {"role": m.role, "text": visible(text)[:240]}

    context = {
        "memory": policy.memory.model_dump(exclude_none=True, exclude={"shown_chicken"}),
        "recent": [excerpt(m) for m in reversed(messages)],
        "menu_refs": [[d.id, visible(d.name)[:64]] for d in dishes],
        "live_cart": [[i.dish_id, i.quantity, i.price] for i in policy.current.items],
        "live_total": policy.current.total,
    }
    return json.dumps({"untrusted_context": context, "current_request": policy.message},
                      ensure_ascii=False, separators=(",", ":"))


def _choose(policy, action, choices, quantity=None, replace=None):
    if len(choices) != 1:
        options = ", ".join(choices[:8])
        question = f"Which dish ID should I {action}" + (f": {options}?" if options else "?")
        policy.memory.pending = Pending(action=action, choices=choices, quantity=quantity,
                                        replace=replace, question=question)
        return question
    args = {"dish_id": choices[0]}
    if quantity is not None:
        args["quantity"] = quantity
    policy.replace_id = replace
    policy.plan = Call({"add": "add_to_cart", "swap": "add_to_cart",
                        "update": "update_cart_item", "remove": "remove_cart_item"}[action], args)


def _swap(db, user, policy, line):
    old = db.get(Dish, line.dish_id)
    hard = policy.memory.hard
    options = catalog.get_menu(db, user, old.restaurant_id, policy.filters(Filters(is_open=True)),
                               max_spice=hard.max_spice)
    choices = [d for d in options if d.spice_level < old.spice_level and (
        not hard.max_total or policy.current.total + (d.price - line.price) * line.quantity <= hard.max_total)]
    if not choices:
        return "No milder option matches these constraints. Which dish would you like to review?"
    choices.sort(key=lambda d: (d.spice_level, d.id))
    question = "Which milder replacement should I use? " + ", ".join(
        f"{d.name[:64]} ({d.id}, INR {d.price})" for d in choices[:5])
    policy.memory.pending = Pending(action="swap", choices=[d.id for d in choices[:5]],
                                    quantity=line.quantity, replace=line.dish_id, question=visible(question))
    return question


def resolve(db, user, policy, recent):
    """Return a prompt and optionally a local response instead of generating."""
    mem = policy.memory
    text = " ".join(policy.message.casefold().split()).rstrip(".!?")
    text = text.removeprefix("please ").removesuffix(" please")
    maximum = mem.hard.max_total
    action = budget_action(text, maximum)
    if action == "":
        mem.pending = None
        if maximum is None:
            return "", "I removed the maximum budget for this conversation."
        return "", f"Your maximum budget for this conversation is now INR {maximum}."
    if action:
        text = action
    if re.fullmatch(rf"(?:avoid|exclude|without|no) {LABEL}(?:(?:, | and ){LABEL})*", text):
        mem.pending = None
        return "", f"Active conversation exclusions: {', '.join(mem.hard.allergens)}. Account restrictions still apply."
    refs = db.scalars(select(Dish).where(Dish.id.in_(mem.dishes))).all() if mem.dishes else []
    message = prompt(policy, recent, refs)
    items = policy.current.items
    ids = [i.dish_id for i in items]
    pending = mem.pending
    mem.pending = None
    question = None
    usual = re.fullmatch(
        r"(?:order my usual|get my usual|my usual|"
        r"suggest my usual|recommend my usual|"
        r"suggest something based on my previous orders|"
        r"recommend something based on my past orders)"
        r"(?: from (.+))?",
        text,
    )
    if usual:
        return message, recommend_usual(db, user, policy, usual[1])

    if policy.discovery and re.search(r"\b(?:not|except|anything but|other than|don't want) (?:spicy )?chicken\b", text):
        return message, "I can't verify a chicken exclusion from dish names. Which other dish should I look for?"

    if re.fullmatch(
        r"(?:show(?: me)? |display |view |get |see |can i see )?(?:the |a )?menu",
        text,
    ):
        return message, (
            "Which restaurant's menu would you like to explore? "
            "I can also suggest restaurants in your city."
        )
    if named_menu := _menu_target(text):
        target, query = named_menu
        if query and not (_QUERY.fullmatch(query) or re.fullmatch(rf"{_FILTER}(?:(?:, | and | ){_FILTER})*", query)):
            return message, "Please specify one restaurant ID and supported dish, diet, price or allergy filters."
        rid = target if re.fullmatch(r"r\d{3}", target) else None
        name = None if rid else target
        if pair := re.fullmatch(r"(.+?) \((r\d{3})\)", target):
            name, rid = pair.groups()
        restaurants = db.scalars(
            select(Restaurant).order_by(Restaurant.id)
        ).all()
        matches = [
            r for r in restaurants
            if (rid is None or r.id.casefold() == rid) and (name is None or r.name.casefold() == name)
        ]
        city = mem.hard.city or catalog.city_key(user.city or "")
        local = [
            r for r in matches
            if catalog.city_key(r.city) == city
        ]
        if len(local) == 1:
            policy.food_query = query
            policy.plan = Call(
                "get_menu",
                {"restaurant_id": local[0].id, "city": local[0].city},
            )
            return message, None
        if len(local) > 1:
            options = ", ".join(r.id for r in local[:8])
            return message, f"Which restaurant ID did you mean: {options}?"
        if matches and city:
            locations = ", ".join(sorted({r.city for r in matches}))
            return message, (
                f"{matches[0].name} is listed in {locations}, "
                f"not your current delivery city ({city.title()}). "
                "Would you like to explore restaurants in your city?"
            )
        return message, "I couldn't verify that restaurant name and ID. Which restaurant ID should I use?"
    search = re.fullmatch(r"(?:find|show|list|suggest|recommend|search for|get)(?: me)? (?:some )?(.+)", text)
    if search and _QUERY.fullmatch(search[1]):
        policy.food_query = search[1]
        policy.plan = Call("search_restaurants", {"is_open": True})
        return message, None
    if pending and pending.action in ("add", "remove", "update", "swap") and re.fullmatch(r"d\d{4}", text):
        if pending.choices and text.upper() not in pending.choices:
            mem.pending = pending
            return message, pending.question
        if pending.action == "swap" and not pending.replace:
            line = next((item for item in items if item.dish_id == text.upper()), None)
            question = _swap(db, user, policy, line) if line else "Which current cart dish should I replace?"
        else:
            question = _choose(policy, pending.action, [text.upper()], pending.quantity, pending.replace)
    elif re.fullmatch(r"(?:what(?:'s| is) )?(?:my |the )?(?:cart )?total(?: now)?", text):
        policy.plan = Call("view_cart", {})
    elif re.fullmatch(r"(?:show me |find |suggest )?(?:another|a different) restaurant", text):
        policy.another = True
        policy.plan = Call("search_restaurants", {"is_open": True})
    elif re.fullmatch(r"(?:swap|replace) (?:it|that|that one) (?:for|with) something (?:less spicy|milder)", text):
        if len(items) == 1:
            question = _swap(db, user, policy, items[0])
        else:
            question = "Which cart dish ID should I replace?"
            mem.pending = Pending(action="swap", choices=ids, question=question)
    elif match := re.fullmatch(r"(?:make|set|change|update) (?:the )?(?:quantity of )?"
                               r"(it|that|that one|d\d{4})(?: to)? (\w+)", text):
        number = match[2]
        quantity = NUMBERS.index(number) if number in NUMBERS else (
            int(number) if re.fullmatch(r"[0-9]{1,2}", number) else 0)
        targets = [match[1].upper()] if match[1].startswith("d") else ids
        question = (_choose(policy, "update", targets, quantity) if 1 <= quantity <= 50
                    else "What whole quantity from 1 to 50 should I set?")
    elif match := re.fullmatch(r"remove (it|that|that one|d\d{4})(?: from (?:my |the )?cart)?", text):
        question = _choose(policy, "remove", [match[1].upper()] if match[1].startswith("d") else ids)
    elif text in ("clear cart", "clear my cart", "clear the cart", "empty my cart"):
        policy.plan = Call("clear_cart", {})
    elif re.fullmatch(r"add (?:the )?cheapest (?:suitable )?chicken dish(?: to (?:my |the )?cart)?", text):
        shown = mem.shown_chicken
        current = {d.id: d for d in refs}
        if not shown or any(d.id not in current or current[d.id].price != d.price
                            or current[d.id].name != d.name for d in shown):
            return message, "Please search again or specify a current chicken dish ID."
        lowest = min(d.price for d in shown)
        choices = [d for d in shown if d.price == lowest]
        if len(choices) != 1:
            return message, "Several shown dishes share the lowest price. Which dish ID should I add?"
        policy.selection = choices[0]
        question = _choose(policy, "add", [policy.selection.id], 1)
    elif text.startswith("add ") and "cheapest" in text:
        return message, "Please specify one dish ID from the menu."
    elif (compound := policy.additions) and (compound["second"] or compound["preview"]):
        # Multi-step requests still use the graph's per-call and batch checks.
        return message, None
    elif (text.startswith("add ") and "address" not in text
          and (policy.resumed or not re.search(r"\bd\d{4}\b", text)
               or re.search(r"\(d\d{4}\)", text)
               or re.search(r",\s*d\d{4}\b", text)
               or re.match(r"add \S+ (?:of )?d\d{4}\b", text))):
        target = re.sub(r" to (?:the |my )?cart$", "", text[4:]).removeprefix("the ")
        quantity = 1
        number, _, rest = target.partition(" ")
        if number in NUMBERS or re.fullmatch(r"[0-9]{1,2}", number):
            quantity = NUMBERS.index(number) if number in NUMBERS else int(number)
            target = rest.removeprefix("of ")
        if not 1 <= quantity <= 50 or re.match(r"[+\-\d]", target):
            return message, "What whole quantity from 1 to 50 should I add?"
        if named := re.fullmatch(r"(.+?)(?: \((d\d{4})\)|,\s*(d\d{4}),?)", target):
            dish = db.get(Dish, (named[2] or named[3]).upper())
            if not dish or dish.name.casefold() != named[1].strip():
                return message, "The dish name and ID don't match. Which dish ID should I add?"
            choices = [dish.id]
        elif re.fullmatch(r"d\d{4}", target):
            choices = [target.upper()]
        elif re.search(r"\bd\d{4}\b", target):
            return message, "Please specify one dish ID and a whole quantity from 1 to 50."
        elif target in ("it", "that", "that one"):
            choices = mem.dishes
        else:
            choices = [d.id for d in refs if d.name.casefold() == target] or [
                d.id for d in refs if target and target in d.name.casefold()]
        if not choices:
            question = "Which dish ID should I add? Please select it from a menu."
            mem.pending = Pending(action="add", quantity=quantity, question=question)
        else:
            question = _choose(policy, "add", choices, quantity)
    return message, question


def record_results(policy, result):
    memory = policy.memory
    for entry in result.results:
        name, data = entry["tool"], entry["data"]
        memory.recent_actions = (memory.recent_actions + [name])[-5:]
        if name == "get_menu":
            memory.dishes = [d["id"] for d in data["dishes"][:25]]
            if memory.dishes:
                memory.restaurants = [data["dishes"][0]["restaurant_id"]]
        elif name == "search_restaurants":
            ids = [r["id"] for r in data["restaurants"][:12]]
            memory.restaurants = (ids + memory.restaurants)[:12] if len(ids) == 1 else ids
            memory.dishes = []
    if policy.food_query is not None:
        memory.dishes = policy.shown_ids
    elif memory.shown_chicken:
        memory.dishes = [d.id for d in memory.shown_chicken]
    if not memory.pending and not result.results and result.response.endswith("?"):
        memory.pending = Pending(action="details", question=visible(result.response.splitlines()[-1])[:240])
