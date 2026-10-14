from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import FileResponse, Http404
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
from .justificatif_fournisseur_services import (
    generer_justificatif_reglement_fournisseur_word,
)
from .models import (
    DetteFournisseur,
    ReglementFournisseur,
    StatutPaiement,
)
from .reglement_fournisseur_forms import (
    AnnulationReglementFournisseurForm,
    ReglementFournisseurForm,
)
from .reglement_fournisseur_services import (
    annuler_reglement_fournisseur,
    enregistrer_reglement_fournisseur,
)
from .views import _proprietaire_de_la_requete


# ==================================================
# CONTRÔLE D'ACCÈS AUX RÈGLEMENTS FOURNISSEURS
# ==================================================
def _reglement_fournisseur_autorise(proprietaire, pk):
    """Retrouve uniquement un règlement de l'espace autorisé."""

    return get_object_or_404(
        ReglementFournisseur.objects.select_related(
            "dette",
            "dette__fournisseur",
        ),
        pk=pk,
        dette__fournisseur__proprietaire=proprietaire,
    )


# ==================================================
# LISTE DES RÈGLEMENTS FOURNISSEURS
# ==================================================
@never_cache
@login_required(login_url="credit:connexion")
@require_GET
def reglement_fournisseur_liste(request):
    """Liste les règlements du propriétaire connecté."""

    proprietaire = _proprietaire_de_la_requete(request)

    recherche = request.GET.get("q", "").strip()
    statut = request.GET.get("statut", "tous")

    if statut not in (
        "tous",
        StatutPaiement.VALIDE,
        StatutPaiement.ANNULE,
    ):
        statut = "tous"

    reglements = (
        ReglementFournisseur.objects.filter(
            dette__fournisseur__proprietaire=proprietaire,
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

        if numero.startswith("REG-"):
            identifiant = numero[4:]

            if (
                identifiant.isascii()
                and identifiant.isdigit()
                and len(identifiant) <= 18
            ):
                criteres |= Q(pk=int(identifiant))

        elif numero.startswith("DF-"):
            identifiant = numero[3:]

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

        reglements = reglements.filter(criteres)

    if statut != "tous":
        reglements = reglements.filter(statut=statut)

    reglements = reglements.order_by(
        "-date_paiement",
        "-pk",
    )

    page_obj = Paginator(reglements, 20).get_page(
        request.GET.get("page"),
    )

    return render(
        request,
        "credit/reglements_fournisseurs/liste.html",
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
# ENREGISTREMENT D'UN RÈGLEMENT FOURNISSEUR
# ==================================================
@never_cache
@login_required(login_url="credit:connexion")
@require_http_methods(["GET", "POST"])
def reglement_fournisseur_creer(request):
    """Enregistre un règlement sur une dette de cet espace."""

    proprietaire = _proprietaire_de_la_requete(request)

    # Contrôle l'accès au formulaire et à son traitement.
    exiger_ecriture_metier(proprietaire)

    if request.method == "POST":
        form = ReglementFournisseurForm(
            request.POST,
            proprietaire=proprietaire,
        )

        if form.is_valid():
            donnees = form.cleaned_data

            try:
                reglement = enregistrer_reglement_fournisseur(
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
                    "credit:reglement_fournisseur_detail",
                    pk=reglement.pk,
                )

    else:
        initial = {}

        # Présélection depuis le détail d'une dette :
        # ?dette=12
        dette_pk = request.GET.get("dette")

        if dette_pk is not None:
            try:
                dette = get_object_or_404(
                    DetteFournisseur.objects.select_related(
                        "fournisseur",
                    ),
                    pk=dette_pk,
                    fournisseur__proprietaire=proprietaire,
                )
            except (ValueError, TypeError, ValidationError):
                raise Http404(
                    "Dette fournisseur introuvable."
                ) from None

            initial["dette"] = dette.pk

        form = ReglementFournisseurForm(
            proprietaire=proprietaire,
            initial=initial,
        )

    return render(
        request,
        "credit/reglements_fournisseurs/formulaire.html",
        {
            "proprietaire": proprietaire,
            "form": form,
            "titre": "Enregistrer un règlement fournisseur",
        },
    )


# ==================================================
# DÉTAIL D'UN RÈGLEMENT FOURNISSEUR
# ==================================================
@never_cache
@login_required(login_url="credit:connexion")
@require_GET
def reglement_fournisseur_detail(request, pk):
    """Affiche les informations d'un règlement fournisseur."""

    proprietaire = _proprietaire_de_la_requete(request)

    reglement = _reglement_fournisseur_autorise(
        proprietaire,
        pk,
    )

    return render(
        request,
        "credit/reglements_fournisseurs/detail.html",
        {
            "proprietaire": proprietaire,
            "ecritures_autorisees": (
                ecriture_metier_autorisee(proprietaire)
            ),
            "reglement": reglement,
            "dette": reglement.dette,
            "fournisseur_metier": reglement.dette.fournisseur,
        },
    )


# ==================================================
# CONFIRMATION D'ANNULATION D'UN RÈGLEMENT
# ==================================================
@never_cache
@login_required(login_url="credit:connexion")
@require_http_methods(["GET", "POST"])
def reglement_fournisseur_annuler(request, pk):
    """Demande un motif puis annule le règlement par POST."""

    proprietaire = _proprietaire_de_la_requete(request)

    reglement = _reglement_fournisseur_autorise(
        proprietaire,
        pk,
    )

    # Un règlement déjà annulé est consultable sans nouvelle écriture.
    if reglement.statut == StatutPaiement.ANNULE:
        return redirect(
            "credit:reglement_fournisseur_detail",
            pk=reglement.pk,
        )

    # Contrôle l'accès à la confirmation et à son traitement.
    exiger_ecriture_metier(proprietaire)

    if request.method == "POST":
        form = AnnulationReglementFournisseurForm(
            request.POST,
        )

        if form.is_valid():
            try:
                reglement = annuler_reglement_fournisseur(
                    proprietaire_id=proprietaire.pk,
                    reglement_id=reglement.pk,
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
                    "credit:reglement_fournisseur_detail",
                    pk=reglement.pk,
                )

    else:
        form = AnnulationReglementFournisseurForm()

    return render(
        request,
        "credit/reglements_fournisseurs/annulation.html",
        {
            "proprietaire": proprietaire,
            "reglement": reglement,
            "dette": reglement.dette,
            "fournisseur_metier": reglement.dette.fournisseur,
            "form": form,
        },
    )


# ==================================================
# TÉLÉCHARGEMENT DU JUSTIFICATIF WORD
# ==================================================
@never_cache
@login_required(login_url="credit:connexion")
@require_GET
def reglement_fournisseur_word(request, pk):
    """Télécharge le document d'un règlement de l'espace autorisé."""

    proprietaire = _proprietaire_de_la_requete(request)

    reglement = _reglement_fournisseur_autorise(
        proprietaire,
        pk,
    )

    if reglement.statut not in (
        StatutPaiement.VALIDE,
        StatutPaiement.ANNULE,
    ):
        raise Http404(
            "Aucun justificatif disponible pour ce statut."
        )

    flux = generer_justificatif_reglement_fournisseur_word(
        reglement,
    )

    if reglement.statut == StatutPaiement.ANNULE:
        nom_fichier = (
            f"Reglement-fournisseur-annule-{reglement.numero}.docx"
        )
    else:
        nom_fichier = (
            f"Justificatif-reglement-fournisseur-"
            f"{reglement.numero}.docx"
        )

    reponse = FileResponse(
        flux,
        as_attachment=True,
        filename=nom_fichier,
        content_type=(
            "application/vnd.openxmlformats-officedocument."
            "wordprocessingml.document"
        ),
    )

    reponse["X-Content-Type-Options"] = "nosniff"

    return reponse