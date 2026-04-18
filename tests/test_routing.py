"""
TDD tests for routing utilities (geocoding + OSRM wrapper).
"""

import pytest
from unittest.mock import patch, MagicMock
from trips.services.routing import get_route, interpolate_point_on_route, _haversine_miles, RoutingError
from trips.services.geocoding import geocode_address, GeocodingError


# ---------------------------------------------------------------------------
# Haversine distance
# ---------------------------------------------------------------------------


class TestHaversine:
    def test_same_point_is_zero(self):
        assert _haversine_miles(38.9, -77.0, 38.9, -77.0) == pytest.approx(0.0, abs=0.001)

    def test_known_distance(self):
        # Washington DC to Philadelphia is roughly 135 miles
        dist = _haversine_miles(38.9072, -77.0369, 39.9526, -75.1652)
        assert 120.0 < dist < 160.0

    def test_symmetry(self):
        d1 = _haversine_miles(38.9, -77.0, 40.0, -75.0)
        d2 = _haversine_miles(40.0, -75.0, 38.9, -77.0)
        assert d1 == pytest.approx(d2, rel=1e-6)


# ---------------------------------------------------------------------------
# Route interpolation
# ---------------------------------------------------------------------------


class TestInterpolation:
    GEOMETRY = {
        "type": "LineString",
        "coordinates": [
            [-77.0369, 38.9072],  # ~0 miles
            [-76.0, 39.0],         # midpoint
            [-75.1652, 39.9526],  # end
        ],
    }

    def test_at_start_returns_first_coord(self):
        lat, lng = interpolate_point_on_route(self.GEOMETRY, 0.0)
        assert lat == pytest.approx(38.9072, abs=0.01)
        assert lng == pytest.approx(-77.0369, abs=0.01)

    def test_beyond_end_returns_last_coord(self):
        lat, lng = interpolate_point_on_route(self.GEOMETRY, 99999.0)
        assert lat == pytest.approx(39.9526, abs=0.01)
        assert lng == pytest.approx(-75.1652, abs=0.01)

    def test_midpoint_is_between_endpoints(self):
        lat, lng = interpolate_point_on_route(self.GEOMETRY, 50.0)
        assert -77.1 < lng < -75.0
        assert 38.8 < lat < 40.1


# ---------------------------------------------------------------------------
# OSRM get_route (mocked)
# ---------------------------------------------------------------------------


class TestGetRoute:
    OSRM_RESPONSE = {
        "code": "Ok",
        "routes": [
            {
                "distance": 563270.0,  # meters (~350 miles)
                "duration": 19800.0,   # seconds (5.5 hours)
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[-77.0, 38.9], [-75.2, 39.9]],
                },
                "legs": [
                    {"distance": 177000.0, "duration": 6300.0},
                    {"distance": 386270.0, "duration": 13500.0},
                ],
            }
        ],
    }

    @patch("trips.services.routing.requests.get")
    def test_returns_distance_in_miles(self, mock_get):
        mock_get.return_value = MagicMock(
            status_code=200, json=lambda: self.OSRM_RESPONSE
        )
        mock_get.return_value.raise_for_status = lambda: None
        result = get_route([(38.9, -77.0), (37.5, -77.4), (39.9, -75.2)])
        assert 300 < result["distance_miles"] < 400

    @patch("trips.services.routing.requests.get")
    def test_returns_duration_in_hours(self, mock_get):
        mock_get.return_value = MagicMock(
            status_code=200, json=lambda: self.OSRM_RESPONSE
        )
        mock_get.return_value.raise_for_status = lambda: None
        result = get_route([(38.9, -77.0), (37.5, -77.4), (39.9, -75.2)])
        assert 4.0 < result["duration_hours"] < 7.0

    @patch("trips.services.routing.requests.get")
    def test_returns_geometry(self, mock_get):
        mock_get.return_value = MagicMock(
            status_code=200, json=lambda: self.OSRM_RESPONSE
        )
        mock_get.return_value.raise_for_status = lambda: None
        result = get_route([(38.9, -77.0), (37.5, -77.4), (39.9, -75.2)])
        assert result["geometry"]["type"] == "LineString"

    @patch("trips.services.routing.requests.get")
    def test_osrm_error_raises_routing_error(self, mock_get):
        mock_get.return_value = MagicMock(
            status_code=200, json=lambda: {"code": "NoRoute", "message": "No route found"}
        )
        mock_get.return_value.raise_for_status = lambda: None
        with pytest.raises(RoutingError):
            get_route([(38.9, -77.0), (39.9, -75.2)])

    def test_fewer_than_two_waypoints_raises(self):
        with pytest.raises(RoutingError):
            get_route([(38.9, -77.0)])


# ---------------------------------------------------------------------------
# Geocoding (mocked)
# ---------------------------------------------------------------------------


class TestGeocoding:
    NOMINATIM_RESPONSE = [
        {
            "lat": "38.9072",
            "lon": "-77.0369",
            "display_name": "Washington, DC, United States",
        }
    ]

    @patch("trips.services.geocoding.requests.get")
    def test_returns_lat_lng(self, mock_get):
        mock_get.return_value = MagicMock(
            status_code=200, json=lambda: self.NOMINATIM_RESPONSE
        )
        mock_get.return_value.raise_for_status = lambda: None
        result = geocode_address("Washington, DC")
        assert result["lat"] == pytest.approx(38.9072, abs=0.001)
        assert result["lng"] == pytest.approx(-77.0369, abs=0.001)

    @patch("trips.services.geocoding.requests.get")
    def test_empty_result_raises_geocoding_error(self, mock_get):
        mock_get.return_value = MagicMock(status_code=200, json=lambda: [])
        mock_get.return_value.raise_for_status = lambda: None
        with pytest.raises(GeocodingError):
            geocode_address("zzz-nonexistent-place-xyz")

    @patch("trips.services.geocoding.requests.get")
    def test_network_error_raises_geocoding_error(self, mock_get):
        import requests as req
        mock_get.side_effect = req.RequestException("timeout")
        with pytest.raises(GeocodingError):
            geocode_address("Washington, DC")
