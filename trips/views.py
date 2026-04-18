from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status

from .serializers import TripInputSerializer
from .services.trip_planner import plan_trip
from .services.geocoding import GeocodingError
from .services.routing import RoutingError


class TripPlanView(APIView):
    """
    POST /api/trips/plan/

    Body:
        {
            "current_location": "Washington, DC",
            "pickup_location": "Richmond, VA",
            "dropoff_location": "Philadelphia, PA",
            "current_cycle_used": 20.5
        }

    Response:
        {
            "route": { ... },
            "eld_logs": [ ... ]
        }
    """

    def post(self, request):
        serializer = TripInputSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(
                {"errors": serializer.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )

        data = serializer.validated_data
        try:
            result = plan_trip(
                current_location=data["current_location"],
                pickup_location=data["pickup_location"],
                dropoff_location=data["dropoff_location"],
                current_cycle_used=data["current_cycle_used"],
            )
        except GeocodingError as exc:
            return Response(
                {"errors": {"geocoding": str(exc)}},
                status=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )
        except RoutingError as exc:
            return Response(
                {"errors": {"routing": str(exc)}},
                status=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )
        except Exception as exc:  # noqa: BLE001
            return Response(
                {"errors": {"server": "An unexpected error occurred. Please try again."}},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        return Response(result, status=status.HTTP_200_OK)
