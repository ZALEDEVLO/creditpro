from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from .abonnement_acces_services import ecriture_metier_autorisee
from .abonnement_services import etat_abonnement
from .models import (
    Abonnement,
    OffreAbonnement,
    ParametresAbonnement,
    TypeOffreAbonnement,
)
from .views import _proprietaire_de_la_requete


# ==================================================
# LIBELLÉS DES ÉTATS D'ABONNEMENT
# ==================================================
LIBELLES_ETATS = {
    "essai": "Essai gratuit en cours",
    "actif": "Abonnement actif",
    "expire_bientot": "Échéance proche",
    "grace": "Période de grâce",
    "expire": "Période expirée",
    "annule": "Période annulée",
    "a_venir": "Période à venir",
}


# ==================================================
# PRÉSENTATION D'UNE PÉRIODE
# ==================================================
def _presentation_periode(abonnement, maintenant, parametres):
    """Prépare les informations d'affichage sans modifier la période."""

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


# ==================================================
# CONSULTATION DE L'ABONNEMENT ET DE L'HISTORIQUE
# ==================================================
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


# ==================================================
# CONSULTATION DES OFFRES
# ==================================================
@never_cache
@login_required(login_url="credit:connexion")
@require_GET
def proprietaire_abonnement_offres(request):
    """Présente les offres et les possibilités de préparation sandbox.

    La sélection provient du paramètre GET "offre".
    Elle n'est pas enregistrée.

    Cette vue :
    - ne crée aucune transaction ;
    - ne lance aucun paiement ;
    - ne crée ni ne prolonge un abonnement.

    L'indicateur preparation_disponible commande uniquement
    l'affichage du formulaire de préparation. Les contrôles
    du propriétaire et de l'abonnement restent effectués
    par la vue POST et les services concernés.
    """

    proprietaire = _proprietaire_de_la_requete(request)
    maintenant = timezone.now()

    parametres = ParametresAbonnement.objects.filter(
        pk=1,
    ).first()

    configuration_presente = parametres is not None

    parametres_affichage = (
        parametres
        if parametres is not None
        else ParametresAbonnement()
    )

    periodes = (
        Abonnement.objects
        .filter(proprietaire=proprietaire)
        .order_by("-debut_le", "-pk")
    )

    periode_actuelle = periodes.filter(
        annule_le__isnull=True,
        debut_le__lte=maintenant,
        fin_grace_le__gt=maintenant,
    ).first()

    periode_future = (
        periodes.filter(
            annule_le__isnull=True,
            debut_le__gt=maintenant,
        )
        .order_by("debut_le", "pk")
        .first()
    )

    periode_reference = (
        periode_actuelle
        or periode_future
        or periodes.first()
    )

    offres = list(
        OffreAbonnement.objects.filter(
            active=True,
            type_offre__in=[
                TypeOffreAbonnement.MENSUELLE,
                TypeOffreAbonnement.ANNUELLE,
            ],
        ).order_by(
            "type_offre",
            "prix",
            "nom",
            "pk",
        )
    )

    code_selectionne = request.GET.get("offre", "")

    offre_selectionnee = next(
        (
            offre
            for offre in offres
            if offre.code == code_selectionne
        ),
        None,
    )

    selection_invalide = bool(
        code_selectionne and offre_selectionnee is None
    )

    # Indicateur d'affichage uniquement.
    # Ne garantit pas que le propriétaire est éligible,
    # ni que toute la configuration PayDunya est complète.
    preparation_disponible = bool(
        configuration_presente
        and getattr(settings, "DEBUG", False)
        and getattr(settings, "PAYDUNYA_ENABLED", False)
        and getattr(settings, "PAYDUNYA_MODE", None) == "test"
    )

    return render(
        request,
        "credit/proprietaire/abonnement_offres.html",
        {
            "proprietaire": proprietaire,
            "offres": offres,
            "offre_selectionnee": offre_selectionnee,
            "selection_invalide": selection_invalide,
            "configuration_presente": configuration_presente,
            "preparation_disponible": preparation_disponible,
            "periode_reference": _presentation_periode(
                periode_reference,
                maintenant,
                parametres_affichage,
            ),
            "ecritures_autorisees": ecriture_metier_autorisee(
                proprietaire,
                maintenant=maintenant,
            ),
        },
    )
