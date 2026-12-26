import math
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..models.commerce import Dish, Restaurant
from ..models.user import Address, User
from ..schemas.commerce import DishData, Filters, MenuItem, RestaurantData, RestaurantResult

CENTERS = {
    "bengaluru": (12.9716, 77.5946), "mumbai": (19.0760, 72.8777),
    "delhi": (28.6139, 77.2090), "hyderabad": (17.3850, 78.4867),
    "chennai": (13.0827, 80.2707), "pune": (18.5204, 73.8567),
}


class CommerceError(Exception):
    def __init__(self, code: str, message: str, status: int = 409):
        self.code, self.message, self.status = code, message, status
        super().__init__(message)


def city_key(city: str):
    key = city.strip().casefold()
    return "bengaluru" if key == "bangalore" else key


def delivery_address(db: Session, user: User, address_id: UUID) -> Address:
    address = db.scalar(select(Address).where(Address.user_id == user.id, Address.id == address_id))
    if not address:
        raise CommerceError("address_missing", "Select one of your saved addresses", 404)
    return address


def travel_minutes(restaurant: Restaurant, address: Address | None) -> int:
    if address and address.latitude is not None and address.longitude is not None:
        dest = address.latitude, address.longitude
    else:
        dest = CENTERS.get(city_key(restaurant.city))
        if not dest:
            raise CommerceError("coordinates_required", "Supply delivery coordinates")
    lat, lng, end_lat, end_lng = map(math.radians, (restaurant.lat, restaurant.lng, *dest))
    a = (math.sin((end_lat - lat) / 2) ** 2
         + math.cos(lat) * math.cos(end_lat) * math.sin((end_lng - lng) / 2) ** 2)
    distance = 2 * 6371 * math.asin(min(1, math.sqrt(a)))
    return math.ceil(distance * 60 / 25)


def allowed(dish: Dish, diet: str, allergens: list[str]) -> bool:
    if not set(allergens).isdisjoint(dish.allergens):
        return False
    return {
        "veg": dish.veg_type == "veg",
        "jain": dish.veg_type == "veg" and dish.jain_friendly,
        "eggetarian": dish.veg_type in ("veg", "egg"),
        "nonveg": True,
    }.get(diet, False)


def require_safe(dish: Dish, user: User):
    if not allowed(dish, user.diet, user.allergens):
        raise CommerceError("unsafe_dish", f"Remove {dish.id}: diet or allergen conflict")


def _matches(db: Session, user: User, f: Filters, restaurant_id: str | None, max_spice=None, dish_filter=None):
    address = delivery_address(db, user, f.address_id) if f.address_id else None
    if address and f.city and city_key(address.city) != city_key(f.city):
        raise CommerceError("city_mismatch", "Choose an address in the requested city", 422)
    query = select(Restaurant).options(selectinload(Restaurant.dishes)).order_by(Restaurant.id)
    if restaurant_id:
        query = query.where(Restaurant.id == restaurant_id)
    if f.is_open is not None:
        query = query.where(Restaurant.is_open == f.is_open)
    for field, value in [(Restaurant.name, f.name), (Restaurant.cuisine, f.cuisine)]:
        if value:
            query = query.where(field.icontains(value, autoescape=True))
    city = address.city if address else f.city or (None if restaurant_id else user.city)
    if city and city_key(city) in CENTERS:
        query = query.where(Restaurant.city == city_key(city).title())
    for r in db.scalars(query):
        if city and city_key(r.city) != city_key(city):
            continue
        if not restaurant_id and r.rating < f.min_rating:
            continue
        travel = travel_minutes(r, address)
        matches = []
        for dish in r.dishes:
            eta = travel + dish.prep_minutes
            if (allowed(dish, user.diet, user.allergens)
                    and (dish_filter is None or dish_filter(dish))
                    and allowed(dish, f.diet or user.diet, f.allergens)
                    and dish.price >= f.min_price
                    and (f.max_price is None or dish.price <= f.max_price)
                    and (max_spice is None or dish.spice_level <= max_spice)
                    and (f.spice_level is None or dish.spice_level == f.spice_level)
                    and (not restaurant_id or dish.rating >= f.min_rating)
                    and (f.max_eta is None or eta <= f.max_eta)):
                matches.append((dish, eta))
        if matches:
            yield r, matches


def search_restaurants(db: Session, user: User, filters: Filters, *,
                       max_spice=None, dish_filter=None) -> list[RestaurantResult]:
    return [RestaurantResult(**RestaurantData.model_validate(r).model_dump(), eta_minutes=min(t for _, t in dishes))
            for r, dishes in _matches(db, user, filters, None, max_spice, dish_filter)]


def get_menu(db: Session, user: User, restaurant_id: str, filters: Filters, *,
             max_spice=None, dish_filter=None) -> list[MenuItem]:
    if not db.get(Restaurant, restaurant_id):
        raise CommerceError("restaurant_missing", "Restaurant not found", 404)
    return [MenuItem(**DishData.model_validate(dish).model_dump(), eta_minutes=eta)
            for _, matches in _matches(db, user, filters, restaurant_id, max_spice, dish_filter)
            for dish, eta in matches]
