import json
from collections.abc import Generator
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    create_engine,
    event,
    func,
    select,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    Session,
    mapped_column,
    relationship,
    sessionmaker,
)

from src.config import settings


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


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


class Restaurant(Base):
    __tablename__ = "restaurants"

    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    city: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    cuisine: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lng: Mapped[float] = mapped_column(Float, nullable=False)
    rating: Mapped[float] = mapped_column(Float, nullable=False)
    open_hours: Mapped[str] = mapped_column(String(50), nullable=False)
    is_open: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    price_band: Mapped[int] = mapped_column(Integer, nullable=False)

    dishes: Mapped[list["Dish"]] = relationship(
        back_populates="restaurant",
        cascade="all, delete-orphan",
    )


class Dish(Base):
    __tablename__ = "dishes"

    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(
        String(16),
        ForeignKey("restaurants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    veg_type: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    jain_friendly: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    spice_level: Mapped[int] = mapped_column(Integer, nullable=False)
    allergens: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    price: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    prep_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    rating: Mapped[float] = mapped_column(Float, nullable=False)

    restaurant: Mapped[Restaurant] = relationship(back_populates="dishes")


class CartItem(Base):
    __tablename__ = "cart_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    dish_id: Mapped[str] = mapped_column(
        String(16),
        ForeignKey("dishes.id", ondelete="CASCADE"),
        nullable=False,
    )
    quantity: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=_utcnow,
        nullable=False,
    )

    dish: Mapped[Dish] = relationship()


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    restaurant_id: Mapped[str] = mapped_column(
        String(16),
        ForeignKey("restaurants.id"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(String(32), default="placed", nullable=False)
    total_amount: Mapped[int] = mapped_column(Integer, nullable=False)
    eta_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    delivery_address: Mapped[str | None] = mapped_column(String(500), nullable=True)
    delivery_lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    delivery_lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=_utcnow,
        nullable=False,
    )

    restaurant: Mapped[Restaurant] = relationship()
    items: Mapped[list["OrderItem"]] = relationship(
        back_populates="order",
        cascade="all, delete-orphan",
    )


class OrderItem(Base):
    __tablename__ = "order_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("orders.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    dish_id: Mapped[str] = mapped_column(
        String(16),
        ForeignKey("dishes.id"),
        nullable=False,
    )
    dish_name: Mapped[str] = mapped_column(String(200), nullable=False)
    unit_price: Mapped[int] = mapped_column(Integer, nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)

    order: Mapped[Order] = relationship(back_populates="items")
    dish: Mapped[Dish] = relationship()


def init_db() -> None:
    """Create all database tables if they do not exist."""
    Base.metadata.create_all(bind=engine)


def seed_db() -> dict[str, int]:
    """Idempotently seed restaurants and dishes from dataset JSON files."""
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
