import json
from collections.abc import Generator

from sqlalchemy import create_engine, event, func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from src.config import settings

connect_args = (
    {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
)

engine = create_engine(
    settings.database_url,
    connect_args=connect_args,
    future=True,
)


@event.listens_for(Engine, "connect")
def _set_sqlite_pragma(dbapi_connection, connection_record) -> None:
    if settings.database_url.startswith("sqlite"):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


SessionLocal = sessionmaker(
    bind=engine,
    autocommit=False,
    autoflush=False,
    expire_on_commit=False,
)


class Base(DeclarativeBase):
    pass


def init_db() -> None:
    """Create all database tables if they do not exist."""
    import src.models  # noqa: F401 - register ORM models on Base.metadata

    Base.metadata.create_all(bind=engine)


def seed_db() -> dict[str, int]:
    """Idempotently seed restaurants and dishes from dataset JSON files."""
    from src.models import Dish, Restaurant

    inserted = {"restaurants": 0, "dishes": 0}

    with SessionLocal() as db:
        restaurant_count = db.scalar(select(func.count(Restaurant.id))) or 0
        if restaurant_count == 0 and settings.restaurants_file.exists():
            raw_restaurants = json.loads(
                settings.restaurants_file.read_text(encoding="utf-8")
            )
            restaurants = [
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
                for item in raw_restaurants
            ]
            db.add_all(restaurants)
            db.commit()
            inserted["restaurants"] = len(restaurants)

        dish_count = db.scalar(select(func.count(Dish.id))) or 0
        if dish_count == 0 and settings.dishes_file.exists():
            raw_dishes = json.loads(settings.dishes_file.read_text(encoding="utf-8"))
            dishes = [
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
                for item in raw_dishes
            ]
            db.add_all(dishes)
            db.commit()
            inserted["dishes"] = len(dishes)

    return inserted


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency that yields a database session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
