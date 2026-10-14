from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from .abonnement_acces_services import ecriture_metier_autorisee
from .abonnement_services import etat_abonnement
from .models import Abonnement, ParametresAbonnement
from .views import _proprietaire_de_la_requete


LIBELLES_ETATS = {
    "essai": "Essai gratuit en cours",
    "actif": "Abonnement actif",
    "expire_bientot": "Échéance proche",
    "grace": "Période de grâce",
    "expire": "Période expirée",
    "annule": "Période annulée",
    "a_venir": "Période à venir",
}


def _presentation_periode(abonnement, maintenant, parametres):
    if abonnement is None:
        return None

    etat = etat_abonnement(
        abonnement,
        maintenant=maintenant,
        parametres=parametres,
    )

    return {
        "abonnement": abonnement,
        "etat": etat,
        "libelle": LIBELLES_ETATS[etat],
    }


@never_cache
@login_required(login_url="credit:connexion")
@require_GET
def proprietaire_abonnement(request):
    """Consulte les périodes du propriétaire sans écrire en base."""

    proprietaire = _proprietaire_de_la_requete(request)
    maintenant = timezone.now()

    parametres = ParametresAbonnement.objects.filter(
        pk=1,
    ).first()

    configuration_presente = parametres is not None

    if parametres is None:
        # Valeurs du modèle utilisées uniquement pour l'affichage
        # du seuil d'échéance proche. Aucun objet n'est enregistré.
        parametres = ParametresAbonnement()

    periodes = (
        Abonnement.objects
        .filter(proprietaire=proprietaire)
        .order_by("-debut_le", "-pk")
    )

    periode_selectionnee = periodes.filter(
        annule_le__isnull=True,
        debut_le__lte=maintenant,
        fin_grace_le__gt=maintenant,
    ).first()

    if periode_selectionnee is None:
        periode_selectionnee = (
            periodes.filter(
                annule_le__isnull=True,
                debut_le__gt=maintenant,
            )
            .order_by("debut_le", "pk")
            .first()
        )

    if periode_selectionnee is None:
        periode_selectionnee = periodes.first()

    page_obj = Paginator(
        periodes,
        20,
    ).get_page(
        request.GET.get("page"),
    )

    historique = [
        _presentation_periode(
            periode,
            maintenant,
            parametres,
        )
        for periode in page_obj.object_list
    ]

    return render(
        request,
        "credit/proprietaire/abonnement.html",
        {
            "proprietaire": proprietaire,
            "periode_selectionnee": _presentation_periode(
                periode_selectionnee,
                maintenant,
                parametres,
            ),
            "historique": historique,
            "page_obj": page_obj,
            "configuration_presente": configuration_presente,
            "ecritures_autorisees": ecriture_metier_autorisee(
                proprietaire,
                maintenant=maintenant,
            ),
        },
    )