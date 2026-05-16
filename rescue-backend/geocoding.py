import httpx
import asyncio
from typing import Optional

# Nominatim endpoint
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"

# Nominatim requires a descriptive User-Agent with contact info
USER_AGENT = "RescueNet Animal Rescue Dispatch/1.0 (hackathon-demo@gmail.com)"

# In-memory cache to avoid re-geocoding the same location string
_cache: dict[str, Optional[tuple[float, float]]] = {}

# Rate-limiter: track time of last request
_last_request_time: float = 0.0


async def geocode_location(location: str) -> Optional[tuple[float, float]]:
    """
    Convert a location string to (lat, lng) using Nominatim / OpenStreetMap.
    Returns (lat, lng) tuple on success, or None if geocoding fails.
    Results are cached in-memory to avoid repeated API calls.
    """
    global _last_request_time

    # Return cached result if available
    if location in _cache:
        return _cache[location]

    # Rate limiting: Nominatim requires at least 1 request per second
    now = asyncio.get_event_loop().time()
    elapsed = now - _last_request_time
    if elapsed < 1.0:
        await asyncio.sleep(1.0 - elapsed)

    params = {
        "q": location,
        "format": "json",
        "limit": 1,
        "addressdetails": 0,
    }
    headers = {"User-Agent": USER_AGENT}

    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(
                NOMINATIM_URL, params=params, headers=headers, timeout=10.0
            )
        _last_request_time = asyncio.get_event_loop().time()

        if response.status_code != 200:
            print(f"[Geocoding] HTTP error {response.status_code} for: {location!r}")
            _cache[location] = None
            return None

        data = response.json()
        if not data:
            print(f"[Geocoding] No results for: {location!r}")
            _cache[location] = None
            return None

        lat = float(data[0]["lat"])
        lng = float(data[0]["lon"])
        print(f"[Geocoding] {location!r} → ({lat}, {lng})")
        coords: tuple[float, float] = (lat, lng)
        _cache[location] = coords
        return coords

    except Exception as exc:
        print(f"[Geocoding] Exception for {location!r}: {exc}")
        _cache[location] = None
        return None
