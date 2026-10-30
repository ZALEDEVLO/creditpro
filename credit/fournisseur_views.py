from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import (
    require_GET,
    require_http_methods,
)

from .abonnement_acces_services import exiger_ecriture_metier
from .fournisseur_forms import FournisseurForm
from .fiche_courante_services import contexte_fiche_courante
from .planification_services import contexte_planning_fiche
from .models import Fournisseur, ReglementFournisseur
from .views import _proprietaire_de_la_requete


# ==================================================
# CONTRÔLES COMMUNS
# ==================================================
def _fournisseur_autorise(proprietaire, pk):
    """Retrouve uniquement un fournisseur de l'espace autorisé."""

    return get_object_or_404(
        Fournisseur,
        pk=pk,
        proprietaire=proprietaire,
    )


def _ajouter_erreurs_validation(form, erreur):
    """Affiche les erreurs du modèle dans le formulaire."""

    if hasattr(erreur, "error_dict"):
        for champ, erreurs in erreur.error_dict.items():
            # Un champ absent du formulaire reçoit une erreur générale.
            champ_formulaire = (
                champ if champ in form.fields else None
            )

            for erreur_champ in erreurs:
                form.add_error(
                    champ_formulaire,
                    erreur_champ,
                )
    else:
        form.add_error(None, erreur)


def _statut_recherche(request):
    """Les listes principales et suggestions ne proposent que les fiches actives."""
    return "actifs"


def _filtrer_statut(fournisseurs, statut):
    if statut == "actifs":
        return fournisseurs.filter(actif=True)

    if statut == "inactifs":
        return fournisseurs.filter(actif=False)

    return fournisseurs


# ==================================================
# LISTE DES FOURNISSEURS
# ==================================================
@never_cache
@login_required(login_url="credit:connexion")
@require_GET
def fournisseur_liste(request):
    """Liste les fournisseurs du propriétaire connecté."""

    proprietaire = _proprietaire_de_la_requete(request)

    recherche = request.GET.get("q", "").strip()
    statut = _statut_recherche(request)

    fournisseurs = Fournisseur.objects.filter(
        proprietaire=proprietaire,
    )

    if recherche:
        fournisseurs = fournisseurs.filter(
            Q(nom__icontains=recherche)
            | Q(telephone__icontains=recherche)
        )

    fournisseurs = _filtrer_statut(
        fournisseurs,
        statut,
    )
    fournisseurs = fournisseurs.order_by("nom", "pk")

    page_obj = Paginator(fournisseurs, 20).get_page(
        request.GET.get("page"),
    )

    return render(
        request,
        "credit/fournisseurs/liste.html",
        {
            "proprietaire": proprietaire,
            "page_obj": page_obj,
            "recherche": recherche,
            "statut": statut,
        },
    )


# ==================================================
# CRÉATION D'UN FOURNISSEUR
# ==================================================
@never_cache
@login_required(login_url="credit:connexion")
@require_http_methods(["GET", "POST"])
def fournisseur_creer(request):
    """Crée une fiche fournisseur dans l'espace connecté."""

    proprietaire = _proprietaire_de_la_requete(request)

    exiger_ecriture_metier(proprietaire)

    if request.method == "POST":
        form = FournisseurForm(request.POST)

        if form.is_valid():
            fournisseur_metier = form.save(commit=False)

            # Ces valeurs sont imposées côté serveur.
            fournisseur_metier.proprietaire = proprietaire
            fournisseur_metier.actif = True

            try:
                fournisseur_metier.full_clean()
            except ValidationError as erreur:
                _ajouter_erreurs_validation(form, erreur)
            else:
                fournisseur_metier.save()

                return redirect(
                    "credit:fournisseur_detail",
                    pk=fournisseur_metier.pk,
                )
    else:
        form = FournisseurForm()

    return render(
        request,
        "credit/fournisseurs/formulaire.html",
        {
            "proprietaire": proprietaire,
            "form": form,
            "fournisseur_metier": None,
            "titre": "Ajouter un fournisseur",
        },
    )


# ==================================================
# DÉTAIL D'UN FOURNISSEUR
# ==================================================
@never_cache
@login_required(login_url="credit:connexion")
@require_GET
def fournisseur_detail(request, pk):
    """Affiche un fournisseur, ses dettes et ses règlements."""

    proprietaire = _proprietaire_de_la_requete(request)

    fournisseur_metier = _fournisseur_autorise(
        proprietaire,
        pk,
    )

    dettes = fournisseur_metier.dettes.order_by(
        "-date",
        "-pk",
    )

    mouvements = (
        ReglementFournisseur.objects.filter(
            dette__fournisseur=fournisseur_metier,
            dette__fournisseur__proprietaire=proprietaire,
        )
        .select_related("dette")
        .order_by("-date_paiement", "-pk")
    )

    return render(
        request,
        "credit/fournisseurs/detail.html",
        {
            "proprietaire": proprietaire,
            "fournisseur_metier": fournisseur_metier,
            **contexte_fiche_courante(dettes, mouvements),
            **contexte_planning_fiche(proprietaire, "fournisseur", fournisseur_metier),
        },
    )


# ==================================================
# MODIFICATION D'UN FOURNISSEUR
# ==================================================
@never_cache
@login_required(login_url="credit:connexion")
@require_http_methods(["GET", "POST"])
def fournisseur_modifier(request, pk):
    """Modifie les coordonnées d'un fournisseur autorisé."""

    proprietaire = _proprietaire_de_la_requete(request)

    fournisseur_metier = _fournisseur_autorise(
        proprietaire,
        pk,
    )

    exiger_ecriture_metier(proprietaire)

    if request.method == "POST":
        # Conserve l'état avant la validation du formulaire.
        actif_initial = fournisseur_metier.actif

        form = FournisseurForm(
            request.POST,
            instance=fournisseur_metier,
        )

        if form.is_valid():
            fournisseur_metier = form.save(commit=False)

            # Le formulaire ne décide ni du propriétaire
            # ni d'une éventuelle réactivation.
            fournisseur_metier.proprietaire = proprietaire
            fournisseur_metier.actif = actif_initial

            try:
                fournisseur_metier.full_clean()
            except ValidationError as erreur:
                _ajouter_erreurs_validation(form, erreur)
            else:
                fournisseur_metier.save(update_fields=[
                    "nom",
                    "telephone",
                    "adresse",
                    "note_interne",
                    "modifie_le",
                ])

                return redirect(
                    "credit:fournisseur_detail",
                    pk=fournisseur_metier.pk,
                )
    else:
        form = FournisseurForm(
            instance=fournisseur_metier,
        )

    return render(
        request,
        "credit/fournisseurs/formulaire.html",
        {
            "proprietaire": proprietaire,
            "form": form,
            "fournisseur_metier": fournisseur_metier,
            "titre": "Modifier le fournisseur",
        },
    )


# ==================================================
# DÉSACTIVATION D'UN FOURNISSEUR
# ==================================================
@never_cache
@login_required(login_url="credit:connexion")
@require_http_methods(["GET", "POST"])
def fournisseur_desactiver(request, pk):
    """Désactive la fiche sans supprimer son historique."""

    proprietaire = _proprietaire_de_la_requete(request)

    fournisseur_metier = _fournisseur_autorise(
        proprietaire,
        pk,
    )

    exiger_ecriture_metier(proprietaire)

    if request.method == "POST":
        fournisseur_metier.actif = False

        fournisseur_metier.save(update_fields=[
            "actif",
            "modifie_le",
        ])

        return redirect(
            "credit:fournisseur_detail",
            pk=fournisseur_metier.pk,
        )

    return render(
        request,
        "credit/fournisseurs/desactivation.html",
        {
            "proprietaire": proprietaire,
            "fournisseur_metier": fournisseur_metier,
        },
    )


# ==================================================
# SUGGESTIONS POUR LA RECHERCHE FOURNISSEURS
# ==================================================
@never_cache
@login_required(login_url="credit:connexion")
@require_GET
def fournisseur_suggestions(request):
    """Propose les noms des fournisseurs de l'espace connecté."""

    proprietaire = _proprietaire_de_la_requete(request)

    recherche = request.GET.get("q", "").strip()
    statut = _statut_recherche(request)

    if not recherche or len(recherche) > 150:
        return JsonResponse({"suggestions": []})

    fournisseurs = Fournisseur.objects.filter(
        proprietaire=proprietaire,
        nom__icontains=recherche,
    )

    fournisseurs = _filtrer_statut(
        fournisseurs,
        statut,
    )

    noms = list(
        fournisseurs.order_by("nom")
        .values_list("nom", flat=True)
        .distinct()[:10]
    )

    return JsonResponse({"suggestions": noms})
