from urllib.parse import urlencode

from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_GET
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .errors import PlanError
from .serializers import RouteQuerySerializer
from .service import plan


@require_GET
@api_view(["GET"])
def route(request):
    serializer = RouteQuerySerializer(data=request.query_params.dict())
    if not serializer.is_valid():
        detail = next(iter(serializer.errors.values()))[0]
        return Response(
            {"error": {"code": detail.code, "message": str(detail)}}, status=400
        )
    try:
        result = plan(**serializer.validated_data)
    except PlanError as exc:
        return Response(
            {"error": {"code": exc.code, "message": str(exc)}}, status=exc.status
        )
    query = {
        k: request.query_params[k]
        for k in serializer.fields
        if k in request.query_params
    }
    return Response({**result, "map_url": reverse("map") + "?" + urlencode(query)})


@require_GET
def route_map(request):
    return render(request, "planner/map.html")
