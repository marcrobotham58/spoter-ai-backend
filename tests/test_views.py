"""
TDD tests for the Trip Plan API endpoint.
External services (geocoding, routing) are mocked.
"""

import pytest
from unittest.mock import patch, MagicMock
from django.urls import reverse
from rest_framework import status


PLAN_URL = "/api/trips/plan/"

MOCK_GEO_CURRENT = {"lat": 38.9072, "lng": -77.0369, "display_name": "Washington, DC"}
MOCK_GEO_PICKUP = {"lat": 37.5407, "lng": -77.4360, "display_name": "Richmond, VA"}
MOCK_GEO_DROPOFF = {"lat": 39.9526, "lng": -75.1652, "display_name": "Philadelphia, PA"}

MOCK_ROUTE = {
    "distance_miles": 350.0,
    "duration_hours": 5.5,
    "geometry": {
        "type": "LineString",
        "coordinates": [
            [-77.0369, 38.9072],
            [-77.4360, 37.5407],
            [-75.1652, 39.9526],
        ],
    },
    "leg_distances_miles": [110.0, 240.0],
    "leg_durations_hours": [1.75, 3.75],
}

VALID_PAYLOAD = {
    "current_location": "Washington, DC",
    "pickup_location": "Richmond, VA",
    "dropoff_location": "Philadelphia, PA",
    "current_cycle_used": 10.0,
}


def _mock_geocode(address: str) -> dict:
    mapping = {
        "Washington, DC": MOCK_GEO_CURRENT,
        "Richmond, VA": MOCK_GEO_PICKUP,
        "Philadelphia, PA": MOCK_GEO_DROPOFF,
    }
    return mapping.get(address, MOCK_GEO_CURRENT)


# ---------------------------------------------------------------------------
# Validation tests (no external calls needed)
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestTripPlanValidation:
    def test_missing_current_location_returns_400(self, api_client):
        payload = {**VALID_PAYLOAD}
        del payload["current_location"]
        response = api_client.post(PLAN_URL, payload, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "current_location" in response.data["errors"]

    def test_missing_pickup_location_returns_400(self, api_client):
        payload = {**VALID_PAYLOAD}
        del payload["pickup_location"]
        response = api_client.post(PLAN_URL, payload, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "pickup_location" in response.data["errors"]

    def test_missing_dropoff_location_returns_400(self, api_client):
        payload = {**VALID_PAYLOAD}
        del payload["dropoff_location"]
        response = api_client.post(PLAN_URL, payload, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "dropoff_location" in response.data["errors"]

    def test_missing_cycle_hours_returns_400(self, api_client):
        payload = {**VALID_PAYLOAD}
        del payload["current_cycle_used"]
        response = api_client.post(PLAN_URL, payload, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "current_cycle_used" in response.data["errors"]

    def test_negative_cycle_hours_returns_400(self, api_client):
        payload = {**VALID_PAYLOAD, "current_cycle_used": -1.0}
        response = api_client.post(PLAN_URL, payload, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_cycle_hours_at_limit_returns_400(self, api_client):
        payload = {**VALID_PAYLOAD, "current_cycle_used": 70.0}
        response = api_client.post(PLAN_URL, payload, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_blank_location_returns_400(self, api_client):
        payload = {**VALID_PAYLOAD, "current_location": ""}
        response = api_client.post(PLAN_URL, payload, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_same_pickup_and_current_returns_400(self, api_client):
        payload = {**VALID_PAYLOAD, "pickup_location": VALID_PAYLOAD["current_location"]}
        response = api_client.post(PLAN_URL, payload, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_same_dropoff_and_pickup_returns_400(self, api_client):
        payload = {**VALID_PAYLOAD, "dropoff_location": VALID_PAYLOAD["pickup_location"]}
        response = api_client.post(PLAN_URL, payload, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST


# ---------------------------------------------------------------------------
# Successful trip plan (mocked external services)
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestTripPlanSuccess:
    @patch("trips.services.trip_planner.get_route", return_value=MOCK_ROUTE)
    @patch("trips.services.trip_planner.geocode_address", side_effect=_mock_geocode)
    def test_returns_200(self, mock_geo, mock_route, api_client):
        response = api_client.post(PLAN_URL, VALID_PAYLOAD, format="json")
        assert response.status_code == status.HTTP_200_OK

    @patch("trips.services.trip_planner.get_route", return_value=MOCK_ROUTE)
    @patch("trips.services.trip_planner.geocode_address", side_effect=_mock_geocode)
    def test_response_has_route_key(self, mock_geo, mock_route, api_client):
        response = api_client.post(PLAN_URL, VALID_PAYLOAD, format="json")
        assert "route" in response.data

    @patch("trips.services.trip_planner.get_route", return_value=MOCK_ROUTE)
    @patch("trips.services.trip_planner.geocode_address", side_effect=_mock_geocode)
    def test_response_has_eld_logs_key(self, mock_geo, mock_route, api_client):
        response = api_client.post(PLAN_URL, VALID_PAYLOAD, format="json")
        assert "eld_logs" in response.data

    @patch("trips.services.trip_planner.get_route", return_value=MOCK_ROUTE)
    @patch("trips.services.trip_planner.geocode_address", side_effect=_mock_geocode)
    def test_route_contains_waypoints(self, mock_geo, mock_route, api_client):
        response = api_client.post(PLAN_URL, VALID_PAYLOAD, format="json")
        waypoints = response.data["route"]["waypoints"]
        types = [w["type"] for w in waypoints]
        assert "start" in types
        assert "pickup" in types
        assert "dropoff" in types

    @patch("trips.services.trip_planner.get_route", return_value=MOCK_ROUTE)
    @patch("trips.services.trip_planner.geocode_address", side_effect=_mock_geocode)
    def test_eld_logs_at_least_one_day(self, mock_geo, mock_route, api_client):
        response = api_client.post(PLAN_URL, VALID_PAYLOAD, format="json")
        assert len(response.data["eld_logs"]) >= 1

    @patch("trips.services.trip_planner.get_route", return_value=MOCK_ROUTE)
    @patch("trips.services.trip_planner.geocode_address", side_effect=_mock_geocode)
    def test_eld_log_has_required_fields(self, mock_geo, mock_route, api_client):
        response = api_client.post(PLAN_URL, VALID_PAYLOAD, format="json")
        log = response.data["eld_logs"][0]
        assert "day_index" in log
        assert "time_blocks" in log
        assert "total_hours" in log
        assert "total_miles" in log
        assert "remarks" in log

    @patch("trips.services.trip_planner.get_route", return_value=MOCK_ROUTE)
    @patch("trips.services.trip_planner.geocode_address", side_effect=_mock_geocode)
    def test_time_blocks_have_status_and_hours(self, mock_geo, mock_route, api_client):
        response = api_client.post(PLAN_URL, VALID_PAYLOAD, format="json")
        for log in response.data["eld_logs"]:
            for block in log["time_blocks"]:
                assert "status" in block
                assert "start_hour" in block
                assert "end_hour" in block
                assert block["status"] in (
                    "off_duty", "sleeper_berth", "driving", "on_duty_not_driving"
                )

    @patch("trips.services.trip_planner.get_route", return_value=MOCK_ROUTE)
    @patch("trips.services.trip_planner.geocode_address", side_effect=_mock_geocode)
    def test_route_total_distance_present(self, mock_geo, mock_route, api_client):
        response = api_client.post(PLAN_URL, VALID_PAYLOAD, format="json")
        assert "total_distance_miles" in response.data["route"]
        assert response.data["route"]["total_distance_miles"] == 350.0


# ---------------------------------------------------------------------------
# Error handling
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestTripPlanErrors:
    @patch(
        "trips.services.trip_planner.geocode_address",
        side_effect=Exception("Address not found"),
    )
    def test_geocoding_failure_returns_422(self, mock_geo, api_client):
        from trips.services.geocoding import GeocodingError
        mock_geo.side_effect = GeocodingError("Address not found: 'zzz'")
        response = api_client.post(PLAN_URL, VALID_PAYLOAD, format="json")
        assert response.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    @patch("trips.services.trip_planner.geocode_address", side_effect=_mock_geocode)
    @patch(
        "trips.services.trip_planner.get_route",
        side_effect=Exception("routing error"),
    )
    def test_routing_failure_returns_422(self, mock_route, mock_geo, api_client):
        from trips.services.routing import RoutingError
        mock_route.side_effect = RoutingError("OSRM returned no route")
        response = api_client.post(PLAN_URL, VALID_PAYLOAD, format="json")
        assert response.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY
