"""Trusted per-turn policy. No policy field is a model or MCP argument."""
import re
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import select

from ..models.commerce import Dish, Restaurant
from ..models.conversation import Conversation
from ..models.user import User
from ..schemas.commerce import Basket, MenuItem
from ..services import cart, catalog
from ..services.catalog import CommerceError
from .memory import CURRENCY, DIETS, Memory, budget_action
from .provider import Call

CART_WRITES = {"add_to_cart", "update_cart_item", "remove_cart_item", "clear_cart"}
CATALOG = {"search_restaurants", "get_menu"}
READS = CATALOG | {"view_cart", "list_addresses"}


def tighter(a, b):
    return b if a is None else a if b is None else min(a, b)


@dataclass
class Policy:
    conversation_id: UUID
    turn_id: UUID
    memory: Memory
    current: Basket
    resumed: bool
    message: str
    plan: Call | None = None
    replace_id: str | None = None
    another: bool = False
    preferences_changed: bool = False
    invalidated_checkout: bool = False
    history_ref: tuple[str, UUID] | None = None
    selection: MenuItem | None = None
    food_query: str | None = None
    shown_ids: list[str] = field(default_factory=list)

    @property
    def request(self):
        text = " ".join(self.message.casefold().split()).rstrip(".!?")
        text = text.removeprefix("please ").removesuffix(" please")
        return budget_action(text, self.memory.hard.max_total) or text

    @property
    def discovery(self):
        if self.plan:
            return self.plan.name in CATALOG
        text = self.request
        return bool(re.search(r"\b(?:find|search|suggest|recommend|restaurants?|menus?|dish(?:es)?|"
                              r"food|meals?|chicken|spicy)\b", text)
                    and not re.match(r"(?:add|save|remove|update|clear) ", text))

    @property
    def food_text(self):
        # A restaurant's name is not a dish requirement.
        return self.food_query if self.food_query is not None else self.request

    @property
    def chicken(self):
        return bool(re.search(r"\bchicken\b", self.food_text))

    @property
    def mild(self):
        return bool(re.search(r"\b(?:(?:not |non[ -]?)(?:too )?spicy|mild|low spice)\b", self.food_text))

    @property
    def spicy(self):
        return not self.mild and bool(re.search(r"\bspicy\b", self.food_text) and not re.search(
            r"\b(?:less|no|prefer|like|love) spicy\b", self.food_text))

    @property
    def additions(self):
        return re.fullmatch(r"add (?:(?P<quantity>[1-9]|[1-4]\d|50) (?:of )?)?(?P<first>d\d{4})"
                            r"(?: and (?P<second>d\d{4}))?(?: to (?:my |the )?cart)?"
                            r"(?P<preview> and (?:then )?preview(?: (?:my |the )?order)?)?", self.request)

    def offered_tools(self):
        if self.discovery:
            return CATALOG
        if match := self.additions:
            return READS | {"add_to_cart"} | ({"preview_order"} if match["preview"] else set())
        if self.request.startswith(("add address ", "save address ")):
            return READS | {"add_address"}
        return READS

    def allows_write(self, call, results):
        """A menu result or previous turn is never authorization for a new write."""
        if self.plan:
            return self.plan == call
        if call.name == "add_address":
            address = call.args["address"].casefold()
            city = call.args["city"].casefold()
            return (set(call.args) == {"address", "city"} and
                    self.request in {f"{verb} address {address}, {city}" for verb in ("add", "save")})
        match = self.additions
        if not match:
            return False
        ids = [s for s in match.group("first", "second") if s]
        if match["second"] and (match["quantity"] or match["second"] == match["first"]):
            return False
        if call.name == "preview_order":
            return bool(match["preview"] and not call.args.get("address_id")
                        and sum(r["tool"] == "add_to_cart" for r in results) == len(ids))
        return (call.name == "add_to_cart" and call.args["quantity"] == int(match["quantity"] or 1)
                and call.args["dish_id"].casefold() in ids)

    def catalog_options(self, user, args):
        filters = self.filters(args)
        if not self.discovery:
            return filters, None
        city = self.memory.hard.city or user.city
        if city and filters.city and catalog.city_key(city) != catalog.city_key(filters.city):
            raise CommerceError("city_mismatch", "Check your selected city")
        chicken, spicy, mild = self.chicken, self.spicy, self.mild
        egg = re.search(r"^(?:(?:spicy|mild|not spicy|non[- ]?spicy) )?egg\b(?![- ]free)", self.food_text)
        remaining = tighter(user.budget, self.memory.hard.max_total)
        if remaining is not None:
            remaining -= self.current.total
        if self.memory.hard.max_total and re.search(
                rf"\b(?:under|below)\s*{CURRENCY}?\s*{self.memory.hard.max_total}\b(?!\s*min)", self.request):
            remaining = tighter(remaining, self.memory.hard.max_total - self.current.total - 1)

        def matches(dish):
            return ((not chicken or (dish.veg_type == "nonveg" and re.search(r"\bchicken\b", dish.name, re.I)))
                    and (not chicken or not re.search(r"\b(?:mock|imitation|plant.based) chicken\b", dish.name, re.I))
                    and (not egg or dish.veg_type == "egg")
                    and (not spicy or dish.spice_level >= 4)
                    and (not mild or dish.spice_level <= 1))

        return filters.model_copy(update={"city": city or filters.city, "is_open": True,
                                          "spice_level": None if spicy else filters.spice_level,
                                          "max_price": tighter(remaining, filters.max_price)}), matches

    def filters(self, args):
        hard = self.memory.hard
        if hard.city and args.city and catalog.city_key(args.city) != hard.city:
            raise CommerceError("city_mismatch", "Check your selected city")
        if hard.cuisine and args.cuisine and args.cuisine.casefold() != hard.cuisine:
            raise CommerceError("constraint_conflict", "Check your cuisine restriction")
        diets = [d for d in (args.diet, hard.diet) if d]
        return args.model_copy(update={
            "city": hard.city or args.city,
            "cuisine": hard.cuisine or args.cuisine,
            "diet": min(diets, key=DIETS.index) if diets else None,
            "allergens": sorted(set(args.allergens) | set(hard.allergens)),
            "max_price": tighter(args.max_price, hard.max_total),
            "max_eta": tighter(args.max_eta, hard.max_eta),
        })

    def validate_cart(self, db, proposed, eta=None):
        # Called after staging the entire change but before invalidation/commit,
        # under the same owner lock. Refresh prices under shared catalog locks.
        if not proposed.items:
            return
        hard = self.memory.hard
        user = db.get(User, proposed.user_id)  # already refreshed and locked by the service
        restaurant = db.get(Restaurant, proposed.items[0].dish.restaurant_id,
                            with_for_update={"read": True}, populate_existing=True)
        cart.ensure_open(restaurant)
        ids = [i.dish_id for i in proposed.items]
        dishes = db.scalars(select(Dish).where(Dish.id.in_(ids)).order_by(Dish.id)
                            .with_for_update(read=True).execution_options(populate_existing=True)).all()
        if len(dishes) != len(ids) or any(d.restaurant_id != restaurant.id for d in dishes):
            raise CommerceError("cart_changed", "Review the current cart")
        for dish in dishes:
            catalog.require_safe(dish, user)
            if self.selection and dish.id == self.selection.id:
                if (dish.name != self.selection.name or dish.price != self.selection.price
                        or dish.restaurant_id != self.selection.restaurant_id
                        or dish.spice_level != self.selection.spice_level or dish.veg_type != "nonveg"
                        or (user.budget and cart.basket(proposed).total > user.budget)
                        or catalog.city_key(restaurant.city) != (hard.city or catalog.city_key(user.city or ""))):
                    raise CommerceError("constraint_conflict", "Review the menu and cart")
            if not catalog.allowed(dish, hard.diet or "nonveg", hard.allergens):
                raise CommerceError("unsafe_dish", "Check your conversation restrictions")
        if hard.max_total and cart.basket(proposed).total > hard.max_total:
            raise CommerceError("maximum_exceeded", "Reduce the cart total")
        if hard.max_eta and eta is None:
            eta = max(d.prep_minutes for d in dishes) + catalog.travel_minutes(restaurant, None)
        if ((hard.city and catalog.city_key(restaurant.city) != hard.city)
                or (hard.cuisine and hard.cuisine not in restaurant.cuisine.casefold())
                or (hard.max_spice is not None and any(d.spice_level > hard.max_spice for d in dishes))
                or (hard.max_eta and eta > hard.max_eta)):
            raise CommerceError("constraint_conflict", "Review your active constraints")

    def invoke(self, db, user, name, args, tool):
        hard, prefs = self.memory.hard, self.memory.preferences
        if name in ("search_restaurants", "get_menu"):
            filters, predicate = self.catalog_options(user, args)
            result = tool.run(db, user, filters, max_spice=hard.max_spice, dish_filter=predicate)
            if name == "search_restaurants":
                rows = result.restaurants
                if self.another:
                    rows[:] = [r for r in rows if r.id not in self.memory.restaurants]
                if prefs.fast_delivery:
                    rows.sort(key=lambda r: r.eta_minutes)
                if prefs.cuisine:
                    rows.sort(key=lambda r: prefs.cuisine not in r.cuisine.casefold())
                if self.another:
                    del rows[1:]
            else:
                if prefs.fast_delivery:
                    result.dishes.sort(key=lambda d: d.eta_minutes)
                if prefs.spice:
                    result.dishes.sort(key=lambda d: d.spice_level, reverse=prefs.spice == "spicy")
            return result

        options = {}
        if not tool.read_only:
            # Fence a stalled worker even if another instance reclaimed its lease.
            active = db.scalar(select(Conversation.id).where(
                Conversation.id == self.conversation_id, Conversation.user_id == user.id,
                Conversation.turn_id == self.turn_id).with_for_update())
            if not active:
                raise CommerceError("turn_conflict", "Conversation changed")
        if name in CART_WRITES or name == "preview_order":
            user = cart.lock_owner(db, user.id)
            if cart.view_cart(db, user) != self.current:
                raise CommerceError("cart_changed", "Review the changed cart")
            options["validate"] = self.validate_cart
            if name == "preview_order":
                args.max_total = tighter(args.max_total, hard.max_total)
            if name == "add_to_cart" and self.replace_id:
                options["replace_id"] = self.replace_id
        result = tool.run(db, user, args, **options)
        if name in CART_WRITES:
            self.current = result
        return result
