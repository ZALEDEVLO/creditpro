from datetime import timedelta

from django.core.paginator import Paginator
from django.db.models import (
    Case,
    CharField,
    Count,
    DateTimeField,
    F,
    IntegerField,
    OuterRef,
    Q,
    Subquery,
    Value,
    When,
)
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from .abonnement_services import (
    etat_abonnement,
    lire_parametres_abonnement,
)
from .administration_views import _controle_acces_administration
from .models import (
    Abonnement,
    OffreAbonnement,
    TypeOffreAbonnement,
)


# ==================================================
# CHOIX DES FILTRES
# ==================================================
CHOIX_OFFRES = [
    (TypeOffreAbonnement.ESSAI, "Essai gratuit"),
    (TypeOffreAbonnement.MENSUELLE, "Mensuelle"),
    (TypeOffreAbonnement.ANNUELLE, "Annuelle"),
]

CHOIX_ETATS = [
    ("actif", "Actif"),
    ("expire_bientot", "Expire bientôt"),
    ("essai", "En essai"),
    ("grace", "En période de grâce"),
    ("expire", "Expiré"),
    ("a_venir", "À venir"),
]


def _choix_echeances(seuil_jours):
    """Construit les libellés avec le seuil actuellement configuré."""

    unite = "jour" if seuil_jours == 1 else "jours"

    if seuil_jours == 1:
        libelle_proches = "Dans le prochain jour"
    else:
        libelle_proches = (
            f"Dans les {seuil_jours} prochains jours"
        )

    return [
        ("proches", libelle_proches),
        ("depassees", "Échéances dépassées"),
        ("futures", f"À plus de {seuil_jours} {unite}"),
    ]


# ==================================================
# UNE PÉRIODE REPRÉSENTATIVE PAR PROPRIÉTAIRE
# ==================================================
def _abonnements_de_suivi(maintenant, *, parametres=None):
    """Prépare le suivi avec le seuil configuré.

    Les échéances et fins de grâce restent celles enregistrées
    sur chaque période.
    """

    if parametres is None:
        parametres = lire_parametres_abonnement()

    periodes_du_proprietaire = (
        Abonnement.objects
        .filter(
            proprietaire_id=OuterRef("proprietaire_id"),
            annule_le__isnull=True,
        )
        .annotate(
            priorite_suivi=Case(
                When(
                    debut_le__lte=maintenant,
                    echeance_le__gt=maintenant,
                    then=Value(0),
                ),
                When(
                    debut_le__lte=maintenant,
                    echeance_le__lte=maintenant,
                    fin_grace_le__gt=maintenant,
                    then=Value(1),
                ),
                When(
                    debut_le__gt=maintenant,
                    then=Value(2),
                ),
                default=Value(3),
                output_field=IntegerField(),
            ),
            debut_futur=Case(
                When(
                    debut_le__gt=maintenant,
                    then=F("debut_le"),
                ),
                default=Value(None),
                output_field=DateTimeField(),
            ),
        )
        .order_by(
            "priorite_suivi",
            "debut_futur",
            "-debut_le",
            "-pk",
        )
    )

    limite_proche = maintenant + timedelta(
        days=parametres.seuil_expiration_jours,
    )

    return (
        Abonnement.objects
        .filter(
            annule_le__isnull=True,
            pk=Subquery(
                periodes_du_proprietaire.values("pk")[:1],
            ),
        )
        .select_related(
            "proprietaire",
            "offre",
        )
        .annotate(
            etat_affiche=Case(
                When(
                    debut_le__gt=maintenant,
                    then=Value("a_venir"),
                ),
                When(
                    fin_grace_le__lte=maintenant,
                    then=Value("expire"),
                ),
                When(
                    echeance_le__lte=maintenant,
                    then=Value("grace"),
                ),
                When(
                    type_offre_applique=TypeOffreAbonnement.ESSAI,
                    then=Value("essai"),
                ),
                When(
                    echeance_le__lte=limite_proche,
                    then=Value("expire_bientot"),
                ),
                default=Value("actif"),
                output_field=CharField(),
            ),
        )
    )


# ==================================================
# LISTE ADMINISTRATIVE DES ABONNEMENTS
# ==================================================
@never_cache
@require_GET
def abonnement_liste_administration(request):
    reponse = _controle_acces_administration(request)

    if reponse is not None:
        return reponse

    configuration = lire_parametres_abonnement()
    maintenant = timezone.now()

    limite_proche = maintenant + timedelta(
        days=configuration.seuil_expiration_jours,
    )

    choix_echeances = _choix_echeances(
        configuration.seuil_expiration_jours,
    )

    abonnements_suivi = _abonnements_de_suivi(
        maintenant,
        parametres=configuration,
    )

    condition_proche = Q(
        debut_le__lte=maintenant,
        echeance_le__gt=maintenant,
        echeance_le__lte=limite_proche,
    )

    # Compteurs globaux, indépendants des filtres.
    statistiques = abonnements_suivi.aggregate(
        actifs=Count(
            "pk",
            filter=Q(
                etat_affiche__in=[
                    "actif",
                    "expire_bientot",
                ],
            ),
        ),
        expirent_bientot=Count(
            "pk",
            filter=condition_proche,
        ),
        expires=Count(
            "pk",
            filter=Q(etat_affiche="expire"),
        ),
        en_essai=Count(
            "pk",
            filter=Q(etat_affiche="essai"),
        ),
        en_grace=Count(
            "pk",
            filter=Q(etat_affiche="grace"),
        ),
        a_venir=Count(
            "pk",
            filter=Q(etat_affiche="a_venir"),
        ),
    )

    recherche = request.GET.get("q", "").strip()[:150]
    offre = request.GET.get("offre", "")
    etat = request.GET.get("etat", "")
    echeance = request.GET.get("echeance", "")

    offres_autorisees = {
        valeur for valeur, _ in CHOIX_OFFRES
    }
    etats_autorises = {
        valeur for valeur, _ in CHOIX_ETATS
    }
    echeances_autorisees = {
        valeur for valeur, _ in choix_echeances
    }

    if offre not in offres_autorisees:
        offre = ""

    if etat not in etats_autorises:
        etat = ""

    if echeance not in echeances_autorisees:
        echeance = ""

    abonnements = abonnements_suivi

    if recherche:
        abonnements = abonnements.filter(
            Q(proprietaire__nom__icontains=recherche)
            | Q(proprietaire__nom_activite__icontains=recherche)
            | Q(proprietaire__telephone__icontains=recherche)
            | Q(proprietaire__email__icontains=recherche)
        )

    if offre:
        abonnements = abonnements.filter(
            type_offre_applique=offre,
        )

    if etat:
        abonnements = abonnements.filter(
            etat_affiche=etat,
        )

    if echeance == "proches":
        abonnements = abonnements.filter(
            condition_proche,
        )

    elif echeance == "depassees":
        abonnements = abonnements.filter(
            echeance_le__lte=maintenant,
        )

    elif echeance == "futures":
        abonnements = abonnements.filter(
            echeance_le__gt=limite_proche,
        )

    abonnements = abonnements.order_by(
        "proprietaire__nom",
        "proprietaire_id",
        "pk",
    )

    page_obj = Paginator(abonnements, 25).get_page(
        request.GET.get("page"),
    )

    parametres_pagination = request.GET.copy()
    parametres_pagination.pop("page", None)

    # Suivi global, indépendant des filtres du tableau.
    renouvellements = (
        abonnements_suivi
        .filter(
            condition_proche
            | Q(etat_affiche__in=["grace", "expire"]),
        )
        .order_by(
            "echeance_le",
            "proprietaire__nom",
            "pk",
        )
    )

    nombre_renouvellements = renouvellements.count()

    return render(
        request,
        "credit/administration/facturation/abonnement_liste.html",
        {
            "administrateur": request.user,
            "page_active": "abonnements",
            "statistiques": statistiques,
            "page_obj": page_obj,
            "recherche": recherche,
            "offre": offre,
            "etat": etat,
            "echeance": echeance,
            "choix_offres": CHOIX_OFFRES,
            "choix_etats": CHOIX_ETATS,
            "choix_echeances": choix_echeances,
            "parametres_pagination": (
                parametres_pagination.urlencode()
            ),
            "renouvellements": renouvellements[:10],
            "nombre_renouvellements": nombre_renouvellements,
        },
    )


# ==================================================
# DÉTAIL D'UNE PÉRIODE D'ABONNEMENT
# ==================================================
@never_cache
@require_GET
def abonnement_detail_administration(request, pk):
    reponse = _controle_acces_administration(request)

    if reponse is not None:
        return reponse

    abonnement = get_object_or_404(
        Abonnement.objects.select_related(
            "proprietaire",
            "offre",
            "attribue_par",
        ),
        pk=pk,
    )

    configuration = lire_parametres_abonnement()

    return render(
        request,
        "credit/administration/facturation/abonnement_detail.html",
        {
            "administrateur": request.user,
            "page_active": "abonnements",
            "abonnement": abonnement,
            "etat": etat_abonnement(
                abonnement,
                parametres=configuration,
            ),
        },
    )


# ==================================================
# CONSULTATION DES OFFRES D'ABONNEMENT
# ==================================================
@never_cache
@require_GET
def offre_liste_administration(request):
    reponse = _controle_acces_administration(request)

    if reponse is not None:
        return reponse

    offres = OffreAbonnement.objects.order_by(
        "prix",
        "nom",
        "pk",
    )

    return render(
        request,
        "credit/administration/facturation/offre_liste.html",
        {
            "administrateur": request.user,
            "page_active": "abonnements",
            "offres": offres,
        },
    )