"""Trusted per-turn policy. No policy field is a model or MCP argument."""
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select

from ..models.commerce import Dish, Restaurant
from ..models.conversation import Conversation
from ..models.user import User
from ..schemas.commerce import Basket
from ..services import cart, catalog
from ..services.catalog import CommerceError
from .memory import DIETS, Memory
from .provider import Call

CART_WRITES = {"add_to_cart", "update_cart_item", "remove_cart_item", "clear_cart"}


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

    def allows_write(self, call, results):
        """A menu result or previous turn is never authorization for a new write."""
        if self.plan:
            return self.plan == call
        if not self.resumed and not results:
            return True  # original single-turn orchestration
        request = self.message.casefold().removeprefix("please ")
        if call.name == "preview_order":
            return request.startswith("preview") or (
                not self.resumed and all(r["tool"] in CART_WRITES for r in results))
        if call.name == "add_address":
            return (request.startswith(("add address", "save address"))
                    and call.args["address"].casefold() in request)
        return (not self.resumed and call.name == "add_to_cart" and request.startswith("add ")
                and call.args["dish_id"].casefold() in request)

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
            result = tool.run(db, user, self.filters(args), max_spice=hard.max_spice)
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
