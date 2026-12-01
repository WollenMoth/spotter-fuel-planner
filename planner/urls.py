from django.urls import path

from . import views

urlpatterns = [
    path("", views.route_map, name="map"),
    path("api/route", views.route, name="route"),
]
