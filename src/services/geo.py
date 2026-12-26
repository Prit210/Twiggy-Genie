import math

from src.config import settings
from src.models import Restaurant, User

# Default city-center fallback coordinates when a user has not set exact lat/lng
CITY_CENTERS: dict[str, tuple[float, float]] = {
    "bengaluru": (12.9716, 77.5946),
    "bangalore": (12.9716, 77.5946),
    "mumbai": (19.0760, 72.8777),
    "delhi": (28.6139, 77.2090),
    "hyderabad": (17.3850, 78.4867),
    "chennai": (13.0827, 80.2707),
    "pune": (18.5204, 73.8567),
}

EARTH_RADIUS_KM = 6371.0


def get_city_center(city: str | None) -> tuple[float, float]:
    """Return fallback (lat, lng) for a supported city, defaulting to Bengaluru."""
    if not city:
        return CITY_CENTERS["bengaluru"]
    return CITY_CENTERS.get(city.strip().lower(), CITY_CENTERS["bengaluru"])


def get_user_coordinates(user: User) -> tuple[float, float]:
    """Return the user's coordinates, falling back to their city center."""
    if user.lat is not None and user.lng is not None:
        return (user.lat, user.lng)
    return get_city_center(user.city)


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Calculate great-circle distance in kilometers between two coordinates."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)

    a = (
        math.sin(d_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    )
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return round(EARTH_RADIUS_KM * c, 2)


def estimate_travel_minutes(distance_km: float) -> int:
    """Estimate travel time in minutes from distance using configured average speed."""
    speed = max(settings.avg_delivery_speed_kmph, 1.0)
    raw_minutes = (distance_km / speed) * 60.0
    # Add a small buffer for pickup/handoff and round up to whole minutes
    return max(5, int(math.ceil(raw_minutes + 3.0)))


def estimate_eta(
    user: User,
    restaurant: Restaurant,
    prep_minutes: int,
) -> tuple[float, int, int]:
    """Return (distance_km, travel_minutes, total_eta_minutes)."""
    user_lat, user_lng = get_user_coordinates(user)
    distance_km = haversine_km(user_lat, user_lng, restaurant.lat, restaurant.lng)
    travel_minutes = estimate_travel_minutes(distance_km)
    eta_minutes = max(0, prep_minutes) + travel_minutes
    return distance_km, travel_minutes, eta_minutes
