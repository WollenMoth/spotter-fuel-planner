from django.db import models
from django.db.models import Q


class CatalogSnapshot(models.Model):
    """The active import. Readers and importers share this row during index rebuilds."""

    id = models.SmallIntegerField(primary_key=True, default=1)
    fingerprint = models.CharField(max_length=64)
    national_median = models.DecimalField(max_digits=15, decimal_places=9)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(id=1), name="catalog_singleton"),
            models.CheckConstraint(
                condition=Q(national_median__gt=0), name="catalog_positive_median"
            ),
        ]


class PricedStation(models.Model):
    opis_id = models.PositiveIntegerField(primary_key=True)
    name = models.CharField(max_length=200)
    address = models.CharField(max_length=250)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=2)
    price = models.DecimalField(max_digits=14, decimal_places=8)
    longitude = models.FloatField(null=True)
    latitude = models.FloatField(null=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(price__gt=0), name="station_positive_price"
            ),
            models.CheckConstraint(
                condition=Q(opis_id__gt=0), name="station_positive_id"
            ),
            models.CheckConstraint(
                condition=Q(latitude__isnull=True, longitude__isnull=True)
                | Q(
                    latitude__isnull=False,
                    longitude__isnull=False,
                    latitude__range=(-90, 90),
                    longitude__range=(-180, 180),
                ),
                name="station_valid_coordinates",
            ),
        ]
        indexes = [
            models.Index(
                fields=["opis_id"],
                condition=Q(longitude__isnull=False),
                name="station_located_id",
            ),
        ]
