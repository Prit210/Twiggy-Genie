"""Idempotent database seeding CLI.

Usage:
    python -m src.db.seed
"""

import json

from sqlalchemy import func, select

from src.config import settings
from src.database import SessionLocal, init_db
from src.models import Dish, Restaurant


def seed_database(only_if_empty: bool = False) -> dict[str, int]:
    """Upsert restaurants (R001-R120) and dishes (D0001-D3000) preserving exact IDs."""
    init_db()
    stats = {"restaurants_upserted": 0, "dishes_upserted": 0}

    with SessionLocal() as db:
        existing_restaurants = db.scalar(select(func.count(Restaurant.id))) or 0
        existing_dishes = db.scalar(select(func.count(Dish.id))) or 0

        if only_if_empty and existing_restaurants > 0 and existing_dishes > 0:
            return stats

        if settings.restaurants_file.exists():
            raw_restaurants = json.loads(
                settings.restaurants_file.read_text(encoding="utf-8")
            )
            for item in raw_restaurants:
                db.merge(
                    Restaurant(
                        id=item["id"],
                        name=item["name"],
                        city=item["city"],
                        cuisine=item["cuisine"],
                        description=item.get("description", ""),
                        lat=item["lat"],
                        lng=item["lng"],
                        rating=item["rating"],
                        open_hours=item["open_hours"],
                        is_open=item["is_open"],
                        price_band=item["price_band"],
                    )
                )
            db.commit()
            stats["restaurants_upserted"] = len(raw_restaurants)

        if settings.dishes_file.exists():
            raw_dishes = json.loads(settings.dishes_file.read_text(encoding="utf-8"))
            for item in raw_dishes:
                db.merge(
                    Dish(
                        id=item["id"],
                        restaurant_id=item["restaurant_id"],
                        name=item["name"],
                        veg_type=item["veg_type"],
                        jain_friendly=item.get("jain_friendly", False),
                        spice_level=item["spice_level"],
                        allergens=item.get("allergens", []),
                        price=item["price"],
                        prep_minutes=item["prep_minutes"],
                        rating=item["rating"],
                    )
                )
            db.commit()
            stats["dishes_upserted"] = len(raw_dishes)

    return stats


def main() -> None:
    stats = seed_database(only_if_empty=False)
    with SessionLocal() as db:
        total_restaurants = db.scalar(select(func.count(Restaurant.id))) or 0
        total_dishes = db.scalar(select(func.count(Dish.id))) or 0
    print(
        f"Seed complete: upserted {stats['restaurants_upserted']} restaurants "
        f"and {stats['dishes_upserted']} dishes "
        f"(DB totals: {total_restaurants} restaurants, {total_dishes} dishes)."
    )


if __name__ == "__main__":
    main()
