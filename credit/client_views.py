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

from .client_forms import ClientForm
from .models import Client, Paiement
from .views import _proprietaire_de_la_requete


# ==================================================
# CONTRÔLES COMMUNS
# ==================================================
def _client_autorise(proprietaire, pk):
    """Retrouve uniquement un client de l'espace autorisé."""

    return get_object_or_404(
        Client,
        pk=pk,
        proprietaire=proprietaire,
    )


def _ajouter_erreurs_validation(form, erreur):
    """Affiche les erreurs du modèle dans le formulaire."""

    if hasattr(erreur, "error_dict"):
        for champ, erreurs in erreur.error_dict.items():
            # Une erreur portant sur un champ absent du formulaire
            # devient une erreur générale.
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
    """Normalise le filtre de statut."""

    statut = request.GET.get("statut", "tous")

    if statut not in ("tous", "actifs", "inactifs"):
        return "tous"

    return statut


def _filtrer_statut(clients, statut):
    if statut == "actifs":
        return clients.filter(actif=True)

    if statut == "inactifs":
        return clients.filter(actif=False)

    return clients


# ==================================================
# LISTE DES CLIENTS
# ==================================================
@never_cache
@login_required(login_url="credit:connexion")
@require_GET
def client_liste(request):
    proprietaire = _proprietaire_de_la_requete(request)

    recherche = request.GET.get("q", "").strip()
    statut = _statut_recherche(request)

    clients = Client.objects.filter(
        proprietaire=proprietaire,
    )

    if recherche:
        clients = clients.filter(
            Q(nom__icontains=recherche)
            | Q(telephone__icontains=recherche)
        )

    clients = _filtrer_statut(clients, statut)
    clients = clients.order_by("nom", "pk")

    page_obj = Paginator(clients, 20).get_page(
        request.GET.get("page"),
    )

    return render(
        request,
        "credit/clients/liste.html",
        {
            "proprietaire": proprietaire,
            "page_obj": page_obj,
            "recherche": recherche,
            "statut": statut,
        },
    )


# ==================================================
# CRÉATION D'UN CLIENT
# ==================================================
@never_cache
@login_required(login_url="credit:connexion")
@require_http_methods(["GET", "POST"])
def client_creer(request):
    proprietaire = _proprietaire_de_la_requete(request)

    if request.method == "POST":
        form = ClientForm(request.POST)

        if form.is_valid():
            client_metier = form.save(commit=False)

            # Ces valeurs sont imposées côté serveur.
            client_metier.proprietaire = proprietaire
            client_metier.actif = True

            try:
                client_metier.full_clean()
            except ValidationError as erreur:
                _ajouter_erreurs_validation(form, erreur)
            else:
                client_metier.save()

                return redirect(
                    "credit:client_detail",
                    pk=client_metier.pk,
                )
    else:
        form = ClientForm()

    return render(
        request,
        "credit/clients/formulaire.html",
        {
            "proprietaire": proprietaire,
            "form": form,
            "client_metier": None,
            "titre": "Ajouter un client",
        },
    )


# ==================================================
# DÉTAIL D'UN CLIENT
# ==================================================
@never_cache
@login_required(login_url="credit:connexion")
@require_GET
def client_detail(request, pk):
    proprietaire = _proprietaire_de_la_requete(request)
    client_metier = _client_autorise(proprietaire, pk)

    dettes = client_metier.dettes.order_by(
        "-date",
        "-pk",
    )

    mouvements = (
        Paiement.objects.filter(
            dette__client=client_metier,
            dette__client__proprietaire=proprietaire,
        )
        .select_related("dette")
        .order_by("-date_paiement", "-pk")
    )

    return render(
        request,
        "credit/clients/detail.html",
        {
            "proprietaire": proprietaire,
            "client_metier": client_metier,
            "dettes": dettes,
            "mouvements": mouvements,
        },
    )


# ==================================================
# MODIFICATION D'UN CLIENT
# ==================================================
@never_cache
@login_required(login_url="credit:connexion")
@require_http_methods(["GET", "POST"])
def client_modifier(request, pk):
    proprietaire = _proprietaire_de_la_requete(request)
    client_metier = _client_autorise(proprietaire, pk)

    if request.method == "POST":
        # Conserve l'état avant que le formulaire ne modifie
        # son instance en mémoire.
        actif_initial = client_metier.actif

        form = ClientForm(
            request.POST,
            instance=client_metier,
        )

        if form.is_valid():
            client_metier = form.save(commit=False)

            # Le formulaire ne décide ni du propriétaire
            # ni d'une éventuelle réactivation.
            client_metier.proprietaire = proprietaire
            client_metier.actif = actif_initial

            try:
                client_metier.full_clean()
            except ValidationError as erreur:
                _ajouter_erreurs_validation(form, erreur)
            else:
                # Ne réécrit ni le propriétaire ni le statut actif.
                client_metier.save(update_fields=[
                    "nom",
                    "telephone",
                    "adresse",
                    "note_interne",
                    "modifie_le",
                ])

                return redirect(
                    "credit:client_detail",
                    pk=client_metier.pk,
                )
    else:
        form = ClientForm(instance=client_metier)

    return render(
        request,
        "credit/clients/formulaire.html",
        {
            "proprietaire": proprietaire,
            "form": form,
            "client_metier": client_metier,
            "titre": "Modifier le client",
        },
    )


# ==================================================
# DÉSACTIVATION D'UN CLIENT
# ==================================================
@never_cache
@login_required(login_url="credit:connexion")
@require_http_methods(["GET", "POST"])
def client_desactiver(request, pk):
    proprietaire = _proprietaire_de_la_requete(request)
    client_metier = _client_autorise(proprietaire, pk)

    if request.method == "POST":
        # Répéter la confirmation laisse simplement
        # la fiche inactive, sans supprimer ses dettes.
        client_metier.actif = False

        client_metier.save(update_fields=[
            "actif",
            "modifie_le",
        ])

        return redirect(
            "credit:client_detail",
            pk=client_metier.pk,
        )

    # GET affiche uniquement la confirmation.
    return render(
        request,
        "credit/clients/desactivation.html",
        {
            "proprietaire": proprietaire,
            "client_metier": client_metier,
        },
    )


# ==================================================
# SUGGESTIONS POUR LA RECHERCHE CLIENTS
# ==================================================
@never_cache
@login_required(login_url="credit:connexion")
@require_GET
def client_suggestions(request):
    """Propose les noms des clients de l'espace connecté."""

    proprietaire = _proprietaire_de_la_requete(request)

    recherche = request.GET.get("q", "").strip()
    statut = _statut_recherche(request)

    if not recherche or len(recherche) > 150:
        return JsonResponse({"suggestions": []})

    clients = Client.objects.filter(
        proprietaire=proprietaire,
        nom__icontains=recherche,
    )

    clients = _filtrer_statut(clients, statut)

    noms = list(
        clients.order_by("nom")
        .values_list("nom", flat=True)
        .distinct()[:10]
    )

    return JsonResponse({"suggestions": noms})