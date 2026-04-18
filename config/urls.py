from django.urls import path, include
from django.http import JsonResponse


def api_root(request):
    return JsonResponse({
        "status": "ok",
        "service": "SpoterAI ELD Trip Planner API",
        "endpoints": {
            "plan_trip": "POST /api/trips/plan/",
        },
    })


urlpatterns = [
    path("", api_root, name="api-root"),
    path("api/", include("trips.urls")),
]
