"""Validate the original v1 JSON pair before opening a write transaction."""
import argparse
import json
from collections import Counter
from pathlib import Path

from pydantic import TypeAdapter, ValidationError
from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError

from backend.app.models.commerce import Dish, Restaurant
from backend.app.schemas.commerce import DishData, RestaurantData


def load_data(root: Path):
    pairs = [p for p in root.rglob("restaurants.json") if p.with_name("dishes.json").is_file()]
    if len(pairs) != 1:
        raise ValueError("Expected exactly one directory containing both JSON files")

    def read(name, schema):
        try:
            rows = TypeAdapter(list[schema]).validate_python(
                json.loads(pairs[0].with_name(name).read_bytes())
            )
        except ValidationError as exc:
            errors = exc.errors(include_input=False)
            raise ValueError(f"{name}: {len(errors)} errors; first at {errors[0]['loc']}: "
                             f"{errors[0]['type']}") from None
        return [row.model_dump() for row in rows]

    restaurants = read("restaurants.json", RestaurantData)
    dishes = read("dishes.json", DishData)
    for rows, prefix, width, size in [(restaurants, "R", 3, 120), (dishes, "D", 4, 3000)]:
        expected = {f"{prefix}{i:0{width}}" for i in range(1, size + 1)}
        if len(rows) != size or {row["id"] for row in rows} != expected:
            raise ValueError(f"Expected {size} unique contiguous {prefix} IDs; got {len(rows)} rows")
    if Counter(d["restaurant_id"] for d in dishes) != {r["id"]: 25 for r in restaurants}:
        raise ValueError("Expected exactly 25 linked dishes per restaurant")
    return restaurants, dishes


def seed(db, data):
    insert = pg_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    for model, rows in zip((Restaurant, Dish), data, strict=True):
        stmt = insert(model.__table__)
        updates = {k: stmt.excluded[k] for k in rows[0] if k != "id"}
        db.execute(stmt.on_conflict_do_update(
            index_elements=["id"], set_={**updates, "updated_at": func.now()}
        ), rows)
    return tuple(map(len, data))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--validate-only", action="store_true")
    args = parser.parse_args()
    try:
        data = load_data(args.data)
        if not args.validate_only:
            from backend.app.core.database import SessionLocal
            with SessionLocal.begin() as db:
                seed(db, data)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    except SQLAlchemyError:
        parser.error("Import failed; check connectivity and migrations")
    action = "Validated" if args.validate_only else "Upserted"
    print(f"{action} {len(data[0])} restaurants and {len(data[1])} dishes")


if __name__ == "__main__":
    main()
