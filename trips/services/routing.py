"""
Routing service using OSRM (Open Source Routing Machine) — no API key required.
Distances returned in miles, durations in hours.
"""

import math
import requests
from typing import List, Tuple
from django.conf import settings


METERS_PER_MILE = 1609.344


class RoutingError(Exception):
    pass


def get_route(waypoints: List[Tuple[float, float]]) -> dict:
    """
    Compute a driving route through the given waypoints via OSRM.

    Args:
        waypoints: list of (lat, lng) tuples in order.

    Returns:
        {
            "distance_miles": float,
            "duration_hours": float,
            "geometry": GeoJSON LineString,
            "leg_distances_miles": [float, ...],  # one per leg
            "leg_durations_hours": [float, ...],
        }

    Raises:
        RoutingError: if the route cannot be computed.
    """
    if len(waypoints) < 2:
        raise RoutingError("At least two waypoints are required.")

    # OSRM expects coordinates as lon,lat
    coords_str = ";".join(f"{lng},{lat}" for lat, lng in waypoints)
    url = f"{settings.OSRM_BASE_URL}/route/v1/driving/{coords_str}"
    params = {
        "overview": "full",
        "geometries": "geojson",
        "steps": "false",
    }

    try:
        response = requests.get(url, params=params, timeout=15)
        response.raise_for_status()
        data = response.json()
    except requests.RequestException as exc:
        raise RoutingError(f"OSRM request failed: {exc}") from exc

    if data.get("code") != "Ok" or not data.get("routes"):
        raise RoutingError(f"OSRM returned no route: {data.get('message', 'unknown error')}")

    route = data["routes"][0]
    total_miles = route["distance"] / METERS_PER_MILE
    total_hours = route["duration"] / 3600.0

    leg_distances = [leg["distance"] / METERS_PER_MILE for leg in route["legs"]]
    leg_durations = [leg["duration"] / 3600.0 for leg in route["legs"]]

    return {
        "distance_miles": round(total_miles, 2),
        "duration_hours": round(total_hours, 4),
        "geometry": route["geometry"],
        "leg_distances_miles": [round(d, 2) for d in leg_distances],
        "leg_durations_hours": [round(h, 4) for h in leg_durations],
    }


def interpolate_point_on_route(geometry: dict, target_miles: float) -> Tuple[float, float]:
    """
    Return the (lat, lng) coordinate on the route geometry at `target_miles` from the start.
    Falls back to the last coordinate if target_miles exceeds total route length.
    """
    coords = geometry["coordinates"]  # [[lng, lat], ...]
    accumulated = 0.0

    for i in range(1, len(coords)):
        p1 = coords[i - 1]
        p2 = coords[i]
        seg_miles = _haversine_miles(p1[1], p1[0], p2[1], p2[0])

        if accumulated + seg_miles >= target_miles:
            frac = (target_miles - accumulated) / seg_miles if seg_miles > 0 else 0
            lat = p1[1] + frac * (p2[1] - p1[1])
            lng = p1[0] + frac * (p2[0] - p1[0])
            return round(lat, 6), round(lng, 6)

        accumulated += seg_miles

    last = coords[-1]
    return round(last[1], 6), round(last[0], 6)


def _haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in miles between two lat/lon pairs."""
    R = 3958.8  # Earth radius in miles
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
