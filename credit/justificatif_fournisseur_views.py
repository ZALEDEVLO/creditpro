from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from .models import ReglementFournisseur, StatutPaiement
from .views import _proprietaire_de_la_requete


# ==================================================
# LISTE DES JUSTIFICATIFS FOURNISSEURS
# ==================================================
@login_required(login_url="credit:connexion")
@never_cache
@require_GET
def justificatif_fournisseur_liste(request):
    """Liste les règlements disposant d'un document Word."""

    proprietaire = _proprietaire_de_la_requete(request)

    recherche = request.GET.get("q", "").strip()
    statut = request.GET.get("statut", "tous")

    if statut not in (
        "tous",
        StatutPaiement.VALIDE,
        StatutPaiement.ANNULE,
    ):
        statut = "tous"

    # Les fournisseurs inactifs restent inclus.
    # Seuls les statuts pris en charge par le service Word
    # sont proposés dans cette liste.
    reglements = (
        ReglementFournisseur.objects.filter(
            dette__fournisseur__proprietaire=proprietaire,
            statut__in=(
                StatutPaiement.VALIDE,
                StatutPaiement.ANNULE,
            ),
        )
        .select_related(
            "dette",
            "dette__fournisseur",
        )
    )

    if recherche:
        criteres = (
            Q(dette__fournisseur__nom__icontains=recherche)
            | Q(dette__fournisseur__telephone__icontains=recherche)
            | Q(reference__icontains=recherche)
        )

        numero = recherche.upper()

        # Recherche par numéro de règlement : REG-000001.
        if numero.startswith("REG-"):
            identifiant = numero[4:]

            if (
                identifiant.isascii()
                and identifiant.isdigit()
                and len(identifiant) <= 18
            ):
                criteres |= Q(pk=int(identifiant))

        # Recherche par numéro de dette : DF-000001.
        elif numero.startswith("DF-"):
            identifiant = numero[3:]

            if (
                identifiant.isascii()
                and identifiant.isdigit()
                and len(identifiant) <= 18
            ):
                criteres |= Q(dette_id=int(identifiant))

        # Un nombre seul recherche l'identifiant du règlement.
        elif (
            numero.isascii()
            and numero.isdigit()
            and len(numero) <= 18
        ):
            criteres |= Q(pk=int(numero))

        reglements = reglements.filter(criteres)

    if statut != "tous":
        reglements = reglements.filter(statut=statut)

    reglements = reglements.order_by("-date_paiement", "-pk")

    page_obj = Paginator(reglements, 20).get_page(
        request.GET.get("page"),
    )

    return render(
        request,
        "credit/justificatifs_fournisseurs/liste.html",
        {
            "proprietaire": proprietaire,
            "page_obj": page_obj,
            "recherche": recherche,
            "statut": statut,
        },
    )