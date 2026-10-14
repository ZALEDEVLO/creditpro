from django.urls import path

from .proprietaire_securite_views import (
    proprietaire_changer_mot_de_passe,
    proprietaire_securite,
)


app_name = "proprietaire_securite"


urlpatterns = [
    path(
        "",
        proprietaire_securite,
        name="detail",
    ),
    path(
        "mot-de-passe/",
        proprietaire_changer_mot_de_passe,
        name="changer_mot_de_passe",
    ),
]