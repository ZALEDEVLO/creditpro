from django.urls import path

from .administration_facturation_views import (
    abonnement_detail_administration,
    abonnement_liste_administration,
    offre_liste_administration,
)
from .administration_parametres_views import (
    parametres_abonnements_administration,
    parametres_general_administration,
    parametres_notifications_administration,
)
from .administration_views import (
    proprietaire_detail_administration,
    proprietaire_etat_administration,
    proprietaire_historique_administration,
    proprietaire_liste_administration,
    proprietaire_modifier_administration,
    tableau_de_bord_administration,
)


app_name = "administration"


urlpatterns = [
    # ==================================================
    # TABLEAU DE BORD
    # ==================================================
    path(
        "",
        tableau_de_bord_administration,
        name="tableau_de_bord",
    ),

    # ==================================================
    # PROPRIÉTAIRES
    # ==================================================
    path(
        "proprietaires/",
        proprietaire_liste_administration,
        name="proprietaire_liste",
    ),
    path(
        "proprietaires/<int:pk>/",
        proprietaire_detail_administration,
        name="proprietaire_detail",
    ),
    path(
        "proprietaires/<int:pk>/modifier/",
        proprietaire_modifier_administration,
        name="proprietaire_modifier",
    ),
    path(
        "proprietaires/<int:pk>/etat/",
        proprietaire_etat_administration,
        name="proprietaire_etat",
    ),
    path(
        "proprietaires/<int:pk>/historique/",
        proprietaire_historique_administration,
        name="proprietaire_historique",
    ),

    # ==================================================
    # ABONNEMENTS ET OFFRES
    # ==================================================
    path(
        "abonnements/",
        abonnement_liste_administration,
        name="abonnement_liste",
    ),
    path(
        "abonnements/offres/",
        offre_liste_administration,
        name="offre_liste",
    ),
    path(
        "abonnements/<int:pk>/",
        abonnement_detail_administration,
        name="abonnement_detail",
    ),

    # ==================================================
    # PARAMÈTRES DE LA PLATEFORME
    # ==================================================
    path(
        "parametres/general/",
        parametres_general_administration,
        name="parametres_general",
    ),
    path(
        "parametres/notifications/",
        parametres_notifications_administration,
        name="parametres_notifications",
    ),
    path(
        "parametres/abonnements/",
        parametres_abonnements_administration,
        name="parametres_abonnements",
    ),
]