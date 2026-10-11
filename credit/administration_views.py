from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_GET, require_http_methods

from .administration_forms import (
    ProprietaireEtatAdministrationForm,
    ProprietaireModificationAdministrationForm,
)
from .models import (
    ActionAdministrationProprietaire,
    HistoriqueAdministrationProprietaire,
    Proprietaire,
)


# ==================================================
# CONTRÔLE COMMUN DES ACCÈS ADMINISTRATIFS
# ==================================================
def _controle_acces_administration(request):
    utilisateur = request.user

    if not utilisateur.is_authenticated:
        return redirect_to_login(
            request.get_full_path(),
            login_url=reverse("admin:login"),
        )

    if not (
        utilisateur.is_active
        and utilisateur.is_staff
        and utilisateur.is_superuser
    ):
        raise PermissionDenied(
            "Vous n'avez pas accès à l'administration de CréditPro."
        )

    return None


# ==================================================
# TABLEAU DE BORD ADMINISTRATIF
# ==================================================
@never_cache
@require_GET
def tableau_de_bord_administration(request):
    reponse = _controle_acces_administration(request)

    if reponse is not None:
        return reponse

    statistiques = Proprietaire.objects.aggregate(
        total=Count("pk"),
        espaces_actifs=Count(
            "pk",
            filter=Q(actif=True),
        ),
        espaces_suspendus=Count(
            "pk",
            filter=Q(actif=False),
        ),
        emails_verifies=Count(
            "pk",
            filter=(
                Q(email__isnull=False)
                & ~Q(email="")
                & Q(email_verifie_le__isnull=False)
            ),
        ),
    )

    derniers_proprietaires = (
        Proprietaire.objects
        .select_related("utilisateur")
        .order_by("-cree_le", "-pk")[:5]
    )

    return render(
        request,
        "credit/administration/tableau_de_bord.html",
        {
            "administrateur": request.user,
            "page_active": "tableau_de_bord",
            "statistiques": statistiques,
            "derniers_proprietaires": derniers_proprietaires,
        },
    )


# ==================================================
# LISTE ADMINISTRATIVE DES PROPRIÉTAIRES
# ==================================================
@never_cache
@require_GET
def proprietaire_liste_administration(request):
    reponse = _controle_acces_administration(request)

    if reponse is not None:
        return reponse

    # Compteurs globaux, indépendants de la recherche et des filtres.
    statistiques = Proprietaire.objects.aggregate(
        total=Count("pk"),
        espaces_actifs=Count(
            "pk",
            filter=Q(actif=True),
        ),
        espaces_suspendus=Count(
            "pk",
            filter=Q(actif=False),
        ),
    )

    recherche = request.GET.get("q", "").strip()[:150]
    espace = request.GET.get("espace", "")
    compte = request.GET.get("compte", "")
    verification = request.GET.get("verification", "")

    if espace not in ("actif", "suspendu"):
        espace = ""

    if compte not in ("actif", "inactif"):
        compte = ""

    if verification not in ("verifie", "non_verifie"):
        verification = ""

    proprietaires = (
        Proprietaire.objects
        .select_related("utilisateur")
        .order_by("nom", "pk")
    )

    if recherche:
        proprietaires = proprietaires.filter(
            Q(nom__icontains=recherche)
            | Q(nom_activite__icontains=recherche)
            | Q(telephone__icontains=recherche)
            | Q(email__icontains=recherche)
            | Q(utilisateur__username__icontains=recherche)
        )

    if espace:
        proprietaires = proprietaires.filter(
            actif=(espace == "actif"),
        )

    if compte:
        proprietaires = proprietaires.filter(
            utilisateur__is_active=(compte == "actif"),
        )

    email_verifie = (
        Q(email__isnull=False)
        & ~Q(email="")
        & Q(email_verifie_le__isnull=False)
    )

    if verification == "verifie":
        proprietaires = proprietaires.filter(email_verifie)
    elif verification == "non_verifie":
        proprietaires = proprietaires.exclude(email_verifie)

    paginator = Paginator(proprietaires, 25)
    page_obj = paginator.get_page(request.GET.get("page"))

    parametres = request.GET.copy()
    parametres.pop("page", None)

    return render(
        request,
        "credit/administration/proprietaire/proprietaire_liste.html",
        {
            "administrateur": request.user,
            "page_active": "proprietaires",
            "statistiques": statistiques,
            "page_obj": page_obj,
            "recherche": recherche,
            "espace": espace,
            "compte": compte,
            "verification": verification,
            "parametres_pagination": parametres.urlencode(),
        },
    )


# ==================================================
# FICHE DÉTAILLÉE D'UN PROPRIÉTAIRE
# ==================================================
@never_cache
@require_GET
def proprietaire_detail_administration(request, pk):
    reponse = _controle_acces_administration(request)

    if reponse is not None:
        return reponse

    proprietaire = get_object_or_404(
        Proprietaire.objects.select_related("utilisateur"),
        pk=pk,
    )

    return render(
        request,
        "credit/administration/proprietaire/proprietaire_detail.html",
        {
            "administrateur": request.user,
            "page_active": "proprietaires",
            "proprietaire": proprietaire,
        },
    )


# ==================================================
# MODIFICATION DU PROFIL D'UN PROPRIÉTAIRE
# ==================================================
@never_cache
@require_http_methods(["GET", "POST"])
@csrf_protect
def proprietaire_modifier_administration(request, pk):
    reponse = _controle_acces_administration(request)

    if reponse is not None:
        return reponse

    if request.method == "POST":
        with transaction.atomic():
            proprietaire = get_object_or_404(
                Proprietaire.objects.select_for_update(),
                pk=pk,
            )

            champs_autorises = [
                "nom",
                "nom_activite",
                "telephone",
                "adresse",
            ]

            valeurs_initiales = {
                champ: getattr(proprietaire, champ)
                for champ in champs_autorises
            }

            form = ProprietaireModificationAdministrationForm(
                request.POST,
                instance=proprietaire,
            )

            if form.is_valid():
                proprietaire = form.save(commit=False)

                champs_modifies = [
                    champ
                    for champ in champs_autorises
                    if getattr(proprietaire, champ)
                    != valeurs_initiales[champ]
                ]

                if champs_modifies:
                    proprietaire.save(
                        update_fields=[
                            *champs_modifies,
                            "modifie_le",
                        ],
                    )

                    HistoriqueAdministrationProprietaire.objects.create(
                        proprietaire=proprietaire,
                        administrateur=request.user,
                        action=(
                            ActionAdministrationProprietaire
                            .MODIFICATION_PROFIL
                        ),
                        champs_modifies=champs_modifies,
                    )

                return redirect(
                    "administration:proprietaire_detail",
                    pk=proprietaire.pk,
                )
    else:
        proprietaire = get_object_or_404(
            Proprietaire,
            pk=pk,
        )

        form = ProprietaireModificationAdministrationForm(
            instance=proprietaire,
        )

    return render(
        request,
        "credit/administration/proprietaire/proprietaire_formulaire.html",
        {
            "administrateur": request.user,
            "page_active": "proprietaires",
            "proprietaire": proprietaire,
            "form": form,
        },
    )


# ==================================================
# SUSPENSION OU RÉACTIVATION DE L'ESPACE
# ==================================================
@never_cache
@require_http_methods(["GET", "POST"])
@csrf_protect
def proprietaire_etat_administration(request, pk):
    reponse = _controle_acces_administration(request)

    if reponse is not None:
        return reponse

    if request.method == "POST":
        form = ProprietaireEtatAdministrationForm(request.POST)

        with transaction.atomic():
            proprietaire = get_object_or_404(
                Proprietaire.objects.select_for_update(),
                pk=pk,
            )

            if form.is_valid():
                action = form.cleaned_data["action"]
                nouvel_etat = action == "reactiver"

                if proprietaire.actif == nouvel_etat:
                    form.add_error(
                        None,
                        (
                            "L'espace est déjà actif."
                            if nouvel_etat
                            else "L'espace est déjà suspendu."
                        ),
                    )
                else:
                    proprietaire.actif = nouvel_etat

                    proprietaire.save(
                        update_fields=[
                            "actif",
                            "modifie_le",
                        ],
                    )

                    action_historique = (
                        ActionAdministrationProprietaire.REACTIVATION_ESPACE
                        if nouvel_etat
                        else ActionAdministrationProprietaire.SUSPENSION_ESPACE
                    )

                    HistoriqueAdministrationProprietaire.objects.create(
                        proprietaire=proprietaire,
                        administrateur=request.user,
                        action=action_historique,
                        motif=form.cleaned_data["motif"],
                        champs_modifies=["actif"],
                    )

                    return redirect(
                        "administration:proprietaire_detail",
                        pk=proprietaire.pk,
                    )
    else:
        proprietaire = get_object_or_404(
            Proprietaire,
            pk=pk,
        )

        action = (
            "suspendre"
            if proprietaire.actif
            else "reactiver"
        )

        form = ProprietaireEtatAdministrationForm(
            initial={"action": action},
        )

    action_proposee = (
        "suspendre"
        if proprietaire.actif
        else "reactiver"
    )

    return render(
        request,
        "credit/administration/proprietaire/proprietaire_etat.html",
        {
            "administrateur": request.user,
            "page_active": "proprietaires",
            "proprietaire": proprietaire,
            "form": form,
            "action_proposee": action_proposee,
            "titre_action": (
                "Suspendre l'espace"
                if action_proposee == "suspendre"
                else "Réactiver l'espace"
            ),
        },
    )


# ==================================================
# HISTORIQUE ADMINISTRATIF DU PROPRIÉTAIRE
# ==================================================
@never_cache
@require_GET
def proprietaire_historique_administration(request, pk):
    reponse = _controle_acces_administration(request)

    if reponse is not None:
        return reponse

    proprietaire = get_object_or_404(
        Proprietaire,
        pk=pk,
    )

    actions = (
        HistoriqueAdministrationProprietaire.objects
        .filter(proprietaire=proprietaire)
        .select_related("administrateur")
        .order_by("-cree_le", "-pk")
    )

    page_obj = Paginator(actions, 25).get_page(
        request.GET.get("page"),
    )

    return render(
        request,
        "credit/administration/proprietaire/proprietaire_historique.html",
        {
            "administrateur": request.user,
            "page_active": "proprietaires",
            "proprietaire": proprietaire,
            "page_obj": page_obj,
        },
    )