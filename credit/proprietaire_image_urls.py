from django.urls import path

from .proprietaire_image_views import (
    proprietaire_image_afficher,
    proprietaire_image_modifier,
    proprietaire_images,
)


app_name = "proprietaire_images"


urlpatterns = [
    path(
        "",
        proprietaire_images,
        name="liste",
    ),
    path(
        "<str:type_image>/modifier/",
        proprietaire_image_modifier,
        name="modifier",
    ),
    path(
        "<str:type_image>/",
        proprietaire_image_afficher,
        name="afficher",
    ),
]