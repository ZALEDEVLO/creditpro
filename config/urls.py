from django.contrib import admin
from django.urls import include, path


handler403 = "credit.erreur_views.acces_refuse"


urlpatterns = [
    path(
        "admin/",
        admin.site.urls,
    ),
    path(
        "gestion/",
        include("credit.administration_urls"),
    ),
    path(
        "mon-espace/images/",
        include(
            "credit.proprietaire_image_urls",
            namespace="proprietaire_images",
        ),
    ),
    path(
        "mon-espace/abonnement/",
        include(
            "credit.proprietaire_abonnement_urls",
            namespace="proprietaire_abonnement",
        ),
    ),
    path(
        "mon-espace/securite/",
        include(
            "credit.proprietaire_securite_urls",
            namespace="proprietaire_securite",
        ),
    ),
    path(
        "",
        include("credit.urls"),
    ),
]

# Socle MA BOUTIQUE : desactive par defaut, aucun endpoint OIDC expose.
urlpatterns += [
    path("mon-espace/ma-boutique/", include("credit.ma_boutique_urls")),
]
