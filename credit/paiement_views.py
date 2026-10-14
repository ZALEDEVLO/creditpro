from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import (
    require_GET,
    require_http_methods,
)

from .abonnement_acces_services import (
    ecriture_metier_autorisee,
    exiger_ecriture_metier,
)
from .models import Dette, Paiement, StatutPaiement
from .paiement_forms import (
    AnnulationEncaissementForm,
    EncaissementClientForm,
)
from .paiement_services import (
    annuler_encaissement,
    enregistrer_encaissement,
)
from .views import _proprietaire_de_la_requete


# ==================================================
# CONTRÔLE D'ACCÈS AUX ENCAISSEMENTS
# ==================================================
def _paiement_autorise(proprietaire, pk):
    """Retrouve uniquement un paiement de l'espace autorisé."""

    return get_object_or_404(
        Paiement.objects.select_related(
            "dette",
            "dette__client",
        ),
        pk=pk,
        dette__client__proprietaire=proprietaire,
    )


# ==================================================
# LISTE DES ENCAISSEMENTS
# ==================================================
@never_cache
@login_required(login_url="credit:connexion")
@require_GET
def paiement_liste(request):
    """Liste les encaissements du propriétaire connecté."""

    proprietaire = _proprietaire_de_la_requete(request)

    recherche = request.GET.get("q", "").strip()
    statut = request.GET.get("statut", "tous")

    if statut not in (
        "tous",
        StatutPaiement.VALIDE,
        StatutPaiement.ANNULE,
    ):
        statut = "tous"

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
        "credit/paiements/liste.html",
        {
            "proprietaire": proprietaire,
            "ecritures_autorisees": (
                ecriture_metier_autorisee(proprietaire)
            ),
            "page_obj": page_obj,
            "recherche": recherche,
            "statut": statut,
        },
    )


# ==================================================
# ENREGISTREMENT D'UN ENCAISSEMENT
# ==================================================
@never_cache
@login_required(login_url="credit:connexion")
@require_http_methods(["GET", "POST"])
def paiement_creer(request):
    """Enregistre un encaissement sur une dette de cet espace."""

    proprietaire = _proprietaire_de_la_requete(request)

    # Contrôle l'accès au formulaire en GET et au traitement en POST.
    exiger_ecriture_metier(proprietaire)

    if request.method == "POST":
        form = EncaissementClientForm(
            request.POST,
            proprietaire=proprietaire,
        )

        if form.is_valid():
            donnees = form.cleaned_data

            try:
                paiement = enregistrer_encaissement(
                    proprietaire_id=proprietaire.pk,
                    dette_id=donnees["dette"].pk,
                    montant=donnees["montant"],
                    date_paiement=donnees["date_paiement"],
                    mode_paiement=donnees["mode_paiement"],
                    reference=donnees["reference"],
                    note_interne=donnees["note_interne"],
                )
            except ValidationError as erreur:
                form.add_error(
                    None,
                    " ".join(erreur.messages),
                )
            else:
                return redirect(
                    "credit:paiement_detail",
                    pk=paiement.pk,
                )

    else:
        initial = {}

        # Présélection depuis le détail d'une dette :
        # /encaissements/ajouter/?dette=12
        dette_pk = request.GET.get("dette")

        if dette_pk is not None:
            try:
                dette = get_object_or_404(
                    Dette.objects.select_related("client"),
                    pk=dette_pk,
                    client__proprietaire=proprietaire,
                )
            except (ValueError, TypeError, ValidationError):
                raise Http404("Dette introuvable.") from None

            initial["dette"] = dette.pk

        form = EncaissementClientForm(
            proprietaire=proprietaire,
            initial=initial,
        )

    return render(
        request,
        "credit/paiements/formulaire.html",
        {
            "proprietaire": proprietaire,
            "form": form,
            "titre": "Enregistrer un encaissement",
        },
    )


# ==================================================
# DÉTAIL D'UN ENCAISSEMENT
# ==================================================
@never_cache
@login_required(login_url="credit:connexion")
@require_GET
def paiement_detail(request, pk):
    """Affiche les informations d'un encaissement."""

    proprietaire = _proprietaire_de_la_requete(request)

    paiement = _paiement_autorise(
        proprietaire,
        pk,
    )

    return render(
        request,
        "credit/paiements/detail.html",
        {
            "proprietaire": proprietaire,
            "ecritures_autorisees": (
                ecriture_metier_autorisee(proprietaire)
            ),
            "paiement": paiement,
            "dette": paiement.dette,
            "client_metier": paiement.dette.client,
        },
    )


# ==================================================
# CONFIRMATION D'ANNULATION
# ==================================================
@never_cache
@login_required(login_url="credit:connexion")
@require_http_methods(["GET", "POST"])
def paiement_annuler(request, pk):
    """Demande un motif puis annule l'encaissement par POST."""

    proprietaire = _proprietaire_de_la_requete(request)

    paiement = _paiement_autorise(
        proprietaire,
        pk,
    )

    # Un paiement déjà annulé ne nécessite aucune nouvelle écriture.
    if paiement.statut == StatutPaiement.ANNULE:
        return redirect(
            "credit:paiement_detail",
            pk=paiement.pk,
        )

    # Contrôle la confirmation en GET et l'annulation en POST.
    exiger_ecriture_metier(proprietaire)

    if request.method == "POST":
        form = AnnulationEncaissementForm(request.POST)

        if form.is_valid():
            try:
                paiement = annuler_encaissement(
                    proprietaire_id=proprietaire.pk,
                    paiement_id=paiement.pk,
                    motif_annulation=(
                        form.cleaned_data["motif_annulation"]
                    ),
                )
            except ValidationError as erreur:
                form.add_error(
                    None,
                    " ".join(erreur.messages),
                )
            else:
                return redirect(
                    "credit:paiement_detail",
                    pk=paiement.pk,
                )

    else:
        form = AnnulationEncaissementForm()

    return render(
        request,
        "credit/paiements/annulation.html",
        {
            "proprietaire": proprietaire,
            "paiement": paiement,
            "dette": paiement.dette,
            "client_metier": paiement.dette.client,
            "form": form,
        },
    )