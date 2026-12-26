"""Render verified facts rather than repeating unsourced model prose."""
import re

from ..schemas.commerce import MenuItem
from .memory import visible

PROMPTS = {
    "HELP": "I can search restaurants, show menus, manage your cart, preview and track orders.",
    "ASK_DISH": "Which dish ID and quantity would you like?",
    "ASK_ADDRESS": "Which delivery address should I use?",
    "ASK_ALLERGEN": "Which allergen should I exclude? Please specify the exact allergen.",
    "ASK_DETAILS": "Could you clarify the meal or action you want?",
}

ERRORS = {
    "iteration_limit": "I reached the step limit. Check completed actions before making a narrower request.",
    "cart_changed": "The cart changed. Please review your cart before trying again.",
    "constraint_conflict": "That conflicts with your active meal constraints.",
    "clarification_required": "Which exact action and item ID do you want?",
    "approval_unavailable": "That action requires a direct request in the secure checkout or cancellation flow.",
    "unsupported_allergen": PROMPTS["ASK_ALLERGEN"],
    "unsafe_dish": "That dish conflicts with your diet or allergens.",
    "maximum_exceeded": "The cart exceeds your maximum budget.",
    "address_required": "Please provide a delivery address.",
    "address_ambiguous": PROMPTS["ASK_ADDRESS"],
    "closed": "The restaurant is closed.",
    "duplicate_mutation": "I stopped a repeated change. Please check the current state.",
    "empty_cart": "Your cart is empty.",
    "rate_limited": "The request limit was reached. Please try again later.",
    "provider_timeout": "Gemini timed out. Check any completed changes before retrying.",
    "turn_timeout": "This turn timed out. Check the current state before retrying.",
}


def discovery_answer(policy, results, error):
    """Only summarize completed catalog calls; the original error remains terminal."""
    menus = [entry["data"]["dishes"] for entry in results if entry["tool"] == "get_menu"]
    candidates = list({d["id"]: d for menu in menus for d in menu}.values())
    if policy.food_query:
        candidates.sort(key=lambda d: (d["price"], d["id"]))
    dishes = candidates[:25]
    restaurants = {r["id"]: r for entry in results if entry["tool"] == "search_restaurants"
                   for r in entry["data"]["restaurants"]}
    prefix = ""
    if error:
        if error in ("iteration_limit", "tool_limit"):
            reason = "Search limit reached."
        elif error in ("clarification_required", "approval_unavailable"):
            reason = "Unrequested action blocked."
        else:
            reason = ERRORS.get(error, "A catalog lookup failed.")
        prefix = f"Search incomplete: {reason}\n"
    if policy.spicy:
        prefix += "Spicy: catalog spice level 4 or 5 out of 5.\n"
    if policy.chicken:
        prefix += "Chicken identified by dish name and nonveg label.\n"
    if re.search(r"\b(?:one|1|a) restaurant\b", policy.request) and restaurants:
        match = next((restaurants[d["restaurant_id"]] for d in dishes if d["restaurant_id"] in restaurants),
                     next(iter(restaurants.values())))
        return prefix + describe("search_restaurants", {"restaurants": [match]})
    if error and not dishes and (policy.food_query is not None or not restaurants):
        return prefix + "No dishes were verified before the search stopped."
    if not menus:
        if (policy.chicken or policy.food_query) and not restaurants:
            return prefix + "No matching dishes could be verified in the restaurants checked."
        return prefix + describe("search_restaurants", {"restaurants": list(restaurants.values())})
    if not dishes:
        return prefix + "No matching dishes could be verified in the menus checked."
    if policy.food_query and restaurants:
        prefix += f"Checked {len(menus)} of {len(restaurants)} matching restaurant menus. "
        prefix += f"Showing {len(dishes)} of {len(candidates)} dishes from those menus.\n"
    answer = "\n".join(f"{d['restaurant_id']}: " + describe("get_menu", {"dishes": [d]}) for d in dishes)
    if visible(answer) == answer:
        policy.shown_ids = [d["id"] for d in dishes]
        if policy.chicken:
            policy.memory.shown_chicken = [MenuItem.model_validate(d) for d in dishes]
    return prefix + answer


def describe(name: str, data: dict) -> str:
    if name == "search_restaurants":
        return "\n".join(
            f"{r['name']} ({r['id']}) - {r['cuisine']}, "
            + (f"about {r['eta_minutes']} min" if r['is_open'] else "closed")
            for r in data["restaurants"]
        ) or "No matching restaurants."
    if name == "get_menu":
        return "\n".join(
            f"{d['name']} ({d['id']}) - INR {d['price']}, about {d['eta_minutes']} min"
            for d in data["dishes"]
        ) or "No matching dishes."
    if name in ("list_addresses", "add_address"):
        rows = data["addresses"] if name == "list_addresses" else [data]
        return "\n".join(f"{a['address']}, {a['city']} ({a['id']})" for a in rows) or "No saved addresses."
    if name == "track_order":
        return f"Order {data['id']}: {data['status']}."
    lines = [f"{i['quantity']} x {i['name']} ({i['dish_id']})" for i in data["items"]]
    if not lines:
        return "Your cart is empty."
    lines.append(f"Total: INR {data['total']}.")
    if name == "preview_order":
        dest = data["delivery"]
        lines.extend([f"Preview only: {data['restaurant']['name']} to {dest['address']}, "
                      f"{dest['city']}, about {data['eta_minutes']} min.", *data["warnings"]])
        if data["requires_high_confirmation"]:
            lines.append("Additional high-value confirmation required.")
        lines.append("No order was placed.")
    return "\n".join(lines)
