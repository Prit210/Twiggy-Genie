from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.config import settings
from src.database import get_db, init_db, seed_db
from src.models import Dish, Restaurant


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize schema and seed dataset on startup."""
    init_db()
    seed_db()
    yield


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    debug=settings.debug,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/", tags=["meta"])
def root() -> dict[str, str]:
    return {
        "name": settings.app_name,
        "version": settings.app_version,
        "status": "ok",
        "docs": "/docs",
    }


@app.get("/health", tags=["meta"])
def health(db: Session = Depends(get_db)) -> dict[str, object]:
    restaurant_count = db.scalar(select(func.count(Restaurant.id))) or 0
    dish_count = db.scalar(select(func.count(Dish.id))) or 0
    return {
        "status": "healthy",
        "restaurants": restaurant_count,
        "dishes": dish_count,
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "src.main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.debug,
    )
