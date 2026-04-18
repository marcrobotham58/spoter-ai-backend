"""
Trip planner: orchestrates geocoding, routing, and HOS scheduling
to produce the full trip plan (route + ELD log sheets).
"""

import math
from typing import List, Tuple
from .geocoding import geocode_address
from .routing import get_route, interpolate_point_on_route
from .hos_calculator import HOSScheduler, DayLog


FUEL_INTERVAL_MILES = 1000.0


def plan_trip(
    current_location: str,
    pickup_location: str,
    dropoff_location: str,
    current_cycle_used: float,
) -> dict:
    """
    Full trip planning pipeline.

    Returns a dict with:
      - route: {waypoints, total_distance_miles, total_drive_time_hours, geometry}
      - eld_logs: list of serialised DayLog objects
    """
    # 1. Geocode all three locations
    current_geo = geocode_address(current_location)
    pickup_geo = geocode_address(pickup_location)
    dropoff_geo = geocode_address(dropoff_location)

    current_coords = (current_geo["lat"], current_geo["lng"])
    pickup_coords = (pickup_geo["lat"], pickup_geo["lng"])
    dropoff_coords = (dropoff_geo["lat"], dropoff_geo["lng"])

    # 2. Get full route: current → pickup → dropoff
    route_data = get_route([current_coords, pickup_coords, dropoff_coords])
    geometry = route_data["geometry"]
    total_miles = route_data["distance_miles"]

    leg1_miles = route_data["leg_distances_miles"][0]
    leg1_hours = route_data["leg_durations_hours"][0]
    leg2_miles = route_data["leg_distances_miles"][1]
    leg2_hours = route_data["leg_durations_hours"][1]

    # 3. Calculate fuel stop positions along the full route
    fuel_stops = _calculate_fuel_stops(total_miles, geometry)

    # 4. Build waypoints list for the frontend map
    waypoints = []
    waypoints.append({
        "type": "start",
        "location": current_geo["display_name"],
        "short_name": current_location,
        "coords": {"lat": current_geo["lat"], "lng": current_geo["lng"]},
    })

    # Add fuel stops within leg 1
    for fs in fuel_stops:
        if fs["mile_marker"] < leg1_miles:
            waypoints.append(fs)

    waypoints.append({
        "type": "pickup",
        "location": pickup_geo["display_name"],
        "short_name": pickup_location,
        "coords": {"lat": pickup_geo["lat"], "lng": pickup_geo["lng"]},
    })

    # Add fuel stops within leg 2
    for fs in fuel_stops:
        if leg1_miles <= fs["mile_marker"] < total_miles:
            waypoints.append(fs)

    waypoints.append({
        "type": "dropoff",
        "location": dropoff_geo["display_name"],
        "short_name": dropoff_location,
        "coords": {"lat": dropoff_geo["lat"], "lng": dropoff_geo["lng"]},
    })

    # 5. HOS scheduling
    scheduler = HOSScheduler(current_cycle_used)

    # Pre-trip
    scheduler.schedule_pre_trip(current_location)

    # Leg 1: current → pickup
    scheduler.schedule_drive_segment(leg1_hours, leg1_miles, current_location, pickup_location)

    # Pickup
    scheduler.schedule_pickup(pickup_location)

    # Leg 2: pickup → dropoff
    scheduler.schedule_drive_segment(leg2_hours, leg2_miles, pickup_location, dropoff_location)

    # Dropoff + post-trip
    scheduler.schedule_dropoff(dropoff_location)
    scheduler.schedule_post_trip(dropoff_location)

    logs = scheduler.get_logs()

    return {
        "route": {
            "waypoints": waypoints,
            "total_distance_miles": total_miles,
            "total_drive_time_hours": round(leg1_hours + leg2_hours, 2),
            "geometry": geometry,
        },
        "eld_logs": [_serialise_day_log(log) for log in logs],
    }


def _calculate_fuel_stops(total_miles: float, geometry: dict) -> List[dict]:
    """Return a list of fuel stop waypoints at every 1,000 miles."""
    stops = []
    marker = FUEL_INTERVAL_MILES
    while marker < total_miles:
        lat, lng = interpolate_point_on_route(geometry, marker)
        stops.append({
            "type": "fuel_stop",
            "location": f"Fuel Stop — Mile {int(marker)}",
            "short_name": f"Fuel Stop (Mile {int(marker)})",
            "coords": {"lat": lat, "lng": lng},
            "mile_marker": marker,
        })
        marker += FUEL_INTERVAL_MILES
    return stops


def _serialise_day_log(log: DayLog) -> dict:
    hours = log.hours_by_status
    return {
        "day_index": log.day_index,
        "total_miles": log.total_miles,
        "time_blocks": [
            {
                "status": b.status,
                "start_hour": round(b.start_hour, 4),
                "end_hour": round(b.end_hour, 4),
                "label": b.label,
            }
            for b in log.time_blocks
        ],
        "remarks": [
            {"hour": round(r.hour, 4), "location": r.location}
            for r in log.remarks
        ],
        "total_hours": {
            "off_duty": round(hours["off_duty"], 2),
            "sleeper_berth": round(hours["sleeper_berth"], 2),
            "driving": round(hours["driving"], 2),
            "on_duty_not_driving": round(hours["on_duty_not_driving"], 2),
        },
    }
