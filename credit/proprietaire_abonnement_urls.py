from django.urls import path

from .proprietaire_abonnement_views import (
    proprietaire_abonnement,
)


app_name = "proprietaire_abonnement"


urlpatterns = [
    path(
        "",
        proprietaire_abonnement,
        name="detail",
    ),
]