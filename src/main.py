import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.api import auth, cart, chat, orders, restaurants, users
from src.config import settings
from src.database import get_db, init_db
from src.db.seed import seed_database
from src.models import Dish, Restaurant

logger = logging.getLogger(__name__)

try:
    from src.mcp.server import mcp_app
except ImportError as exc:
    mcp_app = None
    logger.warning("FastMCP not installed; /mcp endpoint disabled (%s).", exc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize schema, seed empty catalog, and manage FastMCP lifespan."""
    init_db()
    seed_database(only_if_empty=True)
    if mcp_app is not None:
        async with mcp_app.lifespan(app):
            yield
    else:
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

app.include_router(auth.router)
app.include_router(users.router)
app.include_router(restaurants.router)
app.include_router(cart.router)
app.include_router(orders.router)
app.include_router(chat.router)

if mcp_app is not None:
    app.mount("/mcp", mcp_app)

FRONTEND_DIR = Path(__file__).resolve().parent / "frontend"
if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")


@app.get("/", tags=["meta"], include_in_schema=False)
def root():
    index_file = FRONTEND_DIR / "index.html"
    if index_file.exists():
        return FileResponse(index_file)
    return {
        "name": settings.app_name,
        "version": settings.app_version,
        "env": settings.app_env,
        "status": "ok",
        "docs": "/docs",
        "mcp_mounted": mcp_app is not None,
    }


@app.get("/health", tags=["meta"])
def health(db: Session = Depends(get_db)) -> dict[str, object]:
    restaurant_count = db.scalar(select(func.count(Restaurant.id))) or 0
    dish_count = db.scalar(select(func.count(Dish.id))) or 0
    return {
        "status": "healthy",
        "restaurants": restaurant_count,
        "dishes": dish_count,
        "mcp_mounted": mcp_app is not None,
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "src.main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.debug,
    )
