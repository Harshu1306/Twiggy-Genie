"""Idempotent database seed script for Twiggy Genie.

Loads data/restaurants.json (120 rows, R001-R120) and data/dishes.json (3,000 rows,
D0001-D3000) preserving exact IDs and field values. Safe to run repeatedly.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from sqlalchemy.orm import Session

from app.config import REPO_ROOT
from app.db import build_engine
from app.models import Base, Dish, Restaurant

DEFAULT_DATA_DIR = REPO_ROOT / "data"


def seed_database(session: Session, data_dir: Path = DEFAULT_DATA_DIR) -> tuple[int, int]:
    restaurants_path = data_dir / "restaurants.json"
    dishes_path = data_dir / "dishes.json"

    restaurants_raw = json.loads(restaurants_path.read_text(encoding="utf-8"))
    dishes_raw = json.loads(dishes_path.read_text(encoding="utf-8"))

    existing_restaurants = {r.id: r for r in session.query(Restaurant).all()}
    for row in restaurants_raw:
        rid = str(row["id"])
        values = {
            "name": str(row["name"]),
            "city": str(row["city"]),
            "cuisine": str(row["cuisine"]),
            "description": str(row["description"]),
            "lat": float(row["lat"]),
            "lng": float(row["lng"]),
            "rating": float(row["rating"]),
            "open_hours": str(row["open_hours"]),
            "is_open": bool(row["is_open"]),
            "price_band": int(row["price_band"]),
        }
        if rid in existing_restaurants:
            obj = existing_restaurants[rid]
            for k, v in values.items():
                setattr(obj, k, v)
        else:
            session.add(Restaurant(id=rid, **values))

    session.flush()

    existing_dishes = {d.id: d for d in session.query(Dish).all()}
    for row in dishes_raw:
        did = str(row["id"])
        allergens = row.get("allergens")
        if allergens is not None:
            allergens = [str(a).strip().lower() for a in allergens]
        values = {
            "restaurant_id": str(row["restaurant_id"]),
            "name": str(row["name"]),
            "veg_type": str(row["veg_type"]),
            "jain_friendly": bool(row["jain_friendly"]),
            "spice_level": int(row["spice_level"]),
            "allergens": allergens,
            "price": int(row["price"]),
            "prep_minutes": int(row["prep_minutes"]),
            "rating": float(row["rating"]),
        }
        if did in existing_dishes:
            obj = existing_dishes[did]
            for k, v in values.items():
                setattr(obj, k, v)
        else:
            session.add(Dish(id=did, **values))

    session.commit()
    return len(restaurants_raw), len(dishes_raw)


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed Twiggy Genie database from data/")
    parser.add_argument(
        "--database-url",
        default=None,
        help="Optional database URL override (defaults to DATABASE_URL env var)",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=DEFAULT_DATA_DIR,
        help="Path to data directory containing restaurants.json and dishes.json",
    )
    parser.add_argument(
        "--create-tables",
        action="store_true",
        help="Create tables via SQLAlchemy metadata before seeding (use Alembic in prod)",
    )
    args = parser.parse_args()

    engine = build_engine(args.database_url)
    if args.create_tables:
        Base.metadata.create_all(engine)

    with Session(engine) as session:
        rest_count, dish_count = seed_database(session, args.data_dir)

    print(f"Seeded {rest_count} restaurants and {dish_count} dishes successfully.")


if __name__ == "__main__":
    main()
