import math

from app.config import get_settings

# Dataset restaurant centroids for each of the 6 supported cities.
CITY_CENTROIDS: dict[str, tuple[float, float]] = {
    "Bengaluru": (12.96801, 77.58710),
    "Chennai": (13.06893, 80.27467),
    "Delhi": (28.62248, 77.21457),
    "Hyderabad": (17.38923, 78.48036),
    "Mumbai": (19.05897, 72.87822),
    "Pune": (18.51159, 73.87447),
}

CITY_ALIASES: dict[str, str] = {
    "bengaluru": "Bengaluru",
    "bangalore": "Bengaluru",
    "chennai": "Chennai",
    "madras": "Chennai",
    "delhi": "Delhi",
    "new delhi": "Delhi",
    "hyderabad": "Hyderabad",
    "mumbai": "Mumbai",
    "bombay": "Mumbai",
    "pune": "Pune",
}


def normalize_city(city: str) -> str:
    cleaned = city.strip()
    return CITY_ALIASES.get(cleaned.lower(), cleaned)


def get_city_coords(city: str) -> tuple[float, float]:
    canonical = normalize_city(city)
    if canonical in CITY_CENTROIDS:
        return CITY_CENTROIDS[canonical]
    # Fallback to Bengaluru centroid if an unknown city is passed.
    return CITY_CENTROIDS["Bengaluru"]


# Maximum distance (km) from a city's centroid before falling back to the city default.
MAX_CITY_DISTANCE_KM = 50.0


def default_city_address(city: str) -> str:
    canonical = normalize_city(city)
    return f"City Center, {canonical}"


def resolve_location_for_city(
    city: str, lat: float | None, lng: float | None
) -> tuple[float, float, bool]:
    """Resolve user coordinates for a city; fall back to city default if omitted or >50 km away."""
    default_lat, default_lng = get_city_coords(city)
    if lat is None or lng is None:
        return default_lat, default_lng, False
    dist = haversine_km(lat, lng, default_lat, default_lng)
    if dist > MAX_CITY_DISTANCE_KM:
        return default_lat, default_lng, True
    return lat, lng, False


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    earth_radius_km = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlng = math.radians(lng2 - lng1)
    a = (
        math.sin(dlat / 2.0) ** 2
        + math.cos(math.radians(lat1))
        * math.cos(math.radians(lat2))
        * math.sin(dlng / 2.0) ** 2
    )
    return 2.0 * earth_radius_km * math.asin(min(1.0, math.sqrt(a)))


def travel_minutes(
    user_lat: float,
    user_lng: float,
    rest_lat: float,
    rest_lng: float,
    speed_kmh: float | None = None,
) -> float:
    speed = speed_kmh if speed_kmh is not None else get_settings().delivery_speed_kmh
    dist_km = haversine_km(user_lat, user_lng, rest_lat, rest_lng)
    return (dist_km / speed) * 60.0


def dish_eta_minutes(prep_minutes: int, travel_mins: float) -> int:
    """Per-dish ETA = ceil(dish prep time + travel time)."""
    return max(1, math.ceil(prep_minutes + travel_mins))


def cart_eta_minutes(prep_minutes_list: list[int], travel_mins: float) -> int:
    """Per-cart ETA = ceil(longest dish prep time in cart + travel time)."""
    if not prep_minutes_list:
        return max(1, math.ceil(travel_mins))
    return max(1, math.ceil(max(prep_minutes_list) + travel_mins))
