from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from .models import Paiement, StatutPaiement
from .recu_services import generer_recu_paiement_word
from .views import _proprietaire_de_la_requete


# ==================================================
# CONTRÔLE D'ACCÈS AUX REÇUS
# ==================================================
def _paiement_du_recu_autorise(proprietaire, pk):
    """Retrouve un encaissement du propriétaire connecté."""

    return get_object_or_404(
        Paiement.objects.select_related(
            "dette",
            "dette__client",
            "dette__client__proprietaire",
        ),
        pk=pk,
        dette__client__proprietaire=proprietaire,
    )


# ==================================================
# LISTE DES REÇUS CLIENTS
# ==================================================
@never_cache
@login_required(login_url="credit:connexion")
@require_GET
def recu_liste(request):
    """Liste les encaissements et la disponibilité de leur reçu."""

    proprietaire = _proprietaire_de_la_requete(request)

    recherche = request.GET.get("q", "").strip()
    statut = request.GET.get(
        "statut",
        StatutPaiement.VALIDE,
    )

    if statut not in (
        "tous",
        StatutPaiement.VALIDE,
        StatutPaiement.ANNULE,
    ):
        statut = StatutPaiement.VALIDE

    paiements = (
        Paiement.objects.filter(
            dette__client__proprietaire=proprietaire,
        )
        .select_related(
            "dette",
            "dette__client",
        )
    )

    if recherche:
        criteres = (
            Q(dette__client__nom__icontains=recherche)
            | Q(dette__client__telephone__icontains=recherche)
            | Q(reference__icontains=recherche)
        )

        numero = recherche.upper()

        if numero.startswith("PAY-"):
            identifiant = numero[4:]

            if (
                identifiant.isascii()
                and identifiant.isdigit()
                and len(identifiant) <= 18
            ):
                criteres |= Q(pk=int(identifiant))

        elif numero.startswith("DET-"):
            identifiant = numero[4:]

            if (
                identifiant.isascii()
                and identifiant.isdigit()
                and len(identifiant) <= 18
            ):
                criteres |= Q(dette_id=int(identifiant))

        elif (
            numero.isascii()
            and numero.isdigit()
            and len(numero) <= 18
        ):
            criteres |= Q(pk=int(numero))

        paiements = paiements.filter(criteres)

    if statut != "tous":
        paiements = paiements.filter(statut=statut)

    paiements = paiements.order_by(
        "-date_paiement",
        "-pk",
    )

    page_obj = Paginator(paiements, 20).get_page(
        request.GET.get("page"),
    )

    return render(
        request,
        "credit/recus/liste.html",
        {
            "proprietaire": proprietaire,
            "page_obj": page_obj,
            "recherche": recherche,
            "statut": statut,
        },
    )


# ==================================================
# TÉLÉCHARGEMENT DU REÇU WORD
# ==================================================
@never_cache
@login_required(login_url="credit:connexion")
@require_GET
def recu_telecharger_word(request, pk):
    """Télécharge le reçu d'un encaissement validé de cet espace."""

    proprietaire = _proprietaire_de_la_requete(request)

    paiement = _paiement_du_recu_autorise(
        proprietaire,
        pk,
    )

    if paiement.statut != StatutPaiement.VALIDE:
        raise Http404(
            "Le reçu est indisponible : cet encaissement est annulé."
        )

    flux = generer_recu_paiement_word(paiement)

    reponse = FileResponse(
        flux,
        as_attachment=True,
        filename=f"Recu-{paiement.numero}.docx",
        content_type=(
            "application/vnd.openxmlformats-officedocument."
            "wordprocessingml.document"
        ),
    )

    reponse["X-Content-Type-Options"] = "nosniff"

    return reponse