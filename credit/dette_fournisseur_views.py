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

from .dette_fournisseur_forms import DetteFournisseurForm
from .justificatif_fournisseur_services import (
    generer_fiche_dette_fournisseur_word,
)
from .models import (
    DetteFournisseur,
    Fournisseur,
    ReglementFournisseur,
)
from .views import _proprietaire_de_la_requete


# ==================================================
# CONTRÔLE D'ACCÈS AUX DETTES FOURNISSEURS
# ==================================================
def _dette_fournisseur_autorisee(proprietaire, pk):
    """Retrouve uniquement une dette de l'espace autorisé."""

    return get_object_or_404(
        DetteFournisseur.objects.select_related("fournisseur"),
        pk=pk,
        fournisseur__proprietaire=proprietaire,
    )


# ==================================================
# LISTE DES DETTES FOURNISSEURS
# ==================================================
@never_cache
@login_required(login_url="credit:connexion")
@require_GET
def dette_fournisseur_liste(request):
    """Liste les dettes fournisseurs du propriétaire connecté."""

    proprietaire = _proprietaire_de_la_requete(request)

    recherche = request.GET.get("q", "").strip()

    # Les dettes des fournisseurs inactifs restent consultables.
    dettes = (
        DetteFournisseur.objects.filter(
            fournisseur__proprietaire=proprietaire,
        )
        .select_related("fournisseur")
    )

    if recherche:
        criteres = (
            Q(fournisseur__nom__icontains=recherche)
            | Q(fournisseur__telephone__icontains=recherche)
            | Q(description__icontains=recherche)
        )

        # Recherche possible par identifiant ou numéro DF-000001.
        numero = recherche.upper()

        if numero.startswith("DF-"):
            numero = numero[3:]

        if (
            numero.isascii()
            and numero.isdigit()
            and len(numero) <= 18
        ):
            criteres |= Q(pk=int(numero))

        dettes = dettes.filter(criteres)

    dettes = dettes.order_by("-date", "-pk")

    page_obj = Paginator(dettes, 20).get_page(
        request.GET.get("page"),
    )

    return render(
        request,
        "credit/dettes_fournisseurs/liste.html",
        {
            "proprietaire": proprietaire,
            "page_obj": page_obj,
            "recherche": recherche,
        },
    )


# ==================================================
# CRÉATION D'UNE DETTE FOURNISSEUR
# ==================================================
@never_cache
@login_required(login_url="credit:connexion")
@require_http_methods(["GET", "POST"])
def dette_fournisseur_creer(request):
    """Crée une dette pour un fournisseur actif de cet espace."""

    proprietaire = _proprietaire_de_la_requete(request)

    if request.method == "POST":
        form = DetteFournisseurForm(
            request.POST,
            proprietaire=proprietaire,
        )

        if form.is_valid():
            dette = form.save()

            return redirect(
                "credit:dette_fournisseur_detail",
                pk=dette.pk,
            )

    else:
        initial = {}

        # Présélection depuis une fiche fournisseur :
        # ?fournisseur=12
        fournisseur_pk = request.GET.get("fournisseur")

        if fournisseur_pk is not None:
            try:
                fournisseur_metier = get_object_or_404(
                    Fournisseur,
                    pk=fournisseur_pk,
                    proprietaire=proprietaire,
                    actif=True,
                )
            except (ValueError, TypeError, ValidationError):
                raise Http404(
                    "Fournisseur introuvable."
                ) from None

            initial["fournisseur"] = fournisseur_metier.pk

        form = DetteFournisseurForm(
            proprietaire=proprietaire,
            initial=initial,
        )

    return render(
        request,
        "credit/dettes_fournisseurs/formulaire.html",
        {
            "proprietaire": proprietaire,
            "form": form,
            "titre": "Ajouter une dette fournisseur",
        },
    )


# ==================================================
# DÉTAIL D'UNE DETTE FOURNISSEUR
# ==================================================
@never_cache
@login_required(login_url="credit:connexion")
@require_GET
def dette_fournisseur_detail(request, pk):
    """Affiche une dette et son historique de règlements."""

    proprietaire = _proprietaire_de_la_requete(request)

    dette = _dette_fournisseur_autorisee(
        proprietaire,
        pk,
    )

    # Conserve les mouvements validés et annulés dans l'historique.
    mouvements = (
        ReglementFournisseur.objects.filter(
            dette=dette,
            dette__fournisseur__proprietaire=proprietaire,
        )
        .order_by("-date_paiement", "-pk")
    )

    return render(
        request,
        "credit/dettes_fournisseurs/detail.html",
        {
            "proprietaire": proprietaire,
            "dette": dette,
            "fournisseur_metier": dette.fournisseur,
            "mouvements": mouvements,
        },
    )


# ==================================================
# TÉLÉCHARGEMENT WORD D'UNE DETTE FOURNISSEUR
# ==================================================
@never_cache
@login_required(login_url="credit:connexion")
@require_GET
def dette_fournisseur_word(request, pk):
    """Télécharge la fiche Word d'une dette de l'espace autorisé."""

    proprietaire = _proprietaire_de_la_requete(request)

    dette = _dette_fournisseur_autorisee(
        proprietaire,
        pk,
    )

    flux = generer_fiche_dette_fournisseur_word(dette)

    reponse = FileResponse(
        flux,
        as_attachment=True,
        filename=f"Fiche-dette-fournisseur-{dette.numero}.docx",
        content_type=(
            "application/vnd.openxmlformats-officedocument."
            "wordprocessingml.document"
        ),
    )

    reponse["X-Content-Type-Options"] = "nosniff"

    return reponse