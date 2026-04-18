"""
Geocoding service using Nominatim (OpenStreetMap) — no API key required.
"""

import requests
from django.conf import settings


class GeocodingError(Exception):
    pass


def geocode_address(address: str) -> dict:
    """
    Convert a human-readable address to latitude/longitude coordinates.

    Returns:
        {"lat": float, "lng": float, "display_name": str}

    Raises:
        GeocodingError: if the address cannot be resolved.
    """
    url = f"{settings.NOMINATIM_BASE_URL}/search"
    params = {
        "q": address,
        "format": "json",
        "limit": 1,
        "addressdetails": 0,
    }
    headers = {"User-Agent": settings.NOMINATIM_USER_AGENT}

    try:
        response = requests.get(url, params=params, headers=headers, timeout=10)
        response.raise_for_status()
        results = response.json()
    except requests.RequestException as exc:
        raise GeocodingError(f"Nominatim request failed: {exc}") from exc

    if not results:
        raise GeocodingError(f"Address not found: '{address}'")

    top = results[0]
    return {
        "lat": float(top["lat"]),
        "lng": float(top["lon"]),
        "display_name": top.get("display_name", address),
    }
