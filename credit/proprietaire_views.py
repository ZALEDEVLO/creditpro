from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import (
    require_GET,
    require_http_methods,
)

from .proprietaire_forms import (
    EntrepriseProprietaireForm,
    ProfilProprietaireForm,
)
from .proprietaire_services import (
    modifier_entreprise_proprietaire,
    modifier_profil_proprietaire,
)
from .views import _proprietaire_de_la_requete


# ==================================================
# REPORT DES ERREURS DES SERVICES
# ==================================================
def _ajouter_erreurs_service(formulaire, erreur):
    """Reporte les erreurs du service sur le formulaire affiché."""

    if hasattr(erreur, "error_dict"):
        for champ, erreurs in erreur.error_dict.items():
            cible = champ if champ in formulaire.fields else None
            formulaire.add_error(cible, erreurs)
    else:
        formulaire.add_error(None, erreur)


# ==================================================
# AFFICHAGE ET TRAITEMENT COMMUN DES FORMULAIRES
# ==================================================
def _page_formulaire(
    request,
    *,
    classe_formulaire,
    service,
    rubrique,
    titre,
    description,
    route,
    message_succes,
):
    proprietaire = _proprietaire_de_la_requete(request)

    formulaire = classe_formulaire(
        data=request.POST if request.method == "POST" else None,
        instance=proprietaire,
    )

    if request.method == "POST" and formulaire.is_valid():
        try:
            service(
                request=request,
                donnees=formulaire.cleaned_data,
            )
        except ValidationError as erreur:
            _ajouter_erreurs_service(
                formulaire,
                erreur,
            )
        else:
            messages.success(
                request,
                message_succes,
            )
            return redirect(route)

    # Un ModelForm lié peut modifier son instance en mémoire
    # pendant la validation. Relire les informations affichées
    # dans l'en-tête, sans perdre les valeurs du formulaire.
    proprietaire.refresh_from_db()

    return render(
        request,
        "credit/proprietaire/espace.html",
        {
            "proprietaire": proprietaire,
            "form": formulaire,
            "rubrique": rubrique,
            "titre_page": titre,
            "description_page": description,
            "route_formulaire": route,
        },
    )


# ==================================================
# ACCUEIL DU COMPTE PROPRIÉTAIRE
# ==================================================
@never_cache
@login_required(login_url="credit:connexion")
@require_GET
def proprietaire_accueil(request):
    """Affiche l'accueil du compte propriétaire."""

    proprietaire = _proprietaire_de_la_requete(request)

    return render(
        request,
        "credit/proprietaire/espace.html",
        {
            "proprietaire": proprietaire,
            "rubrique": "accueil",
            "titre_page": "Mon espace",
            "description_page": (
                "Retrouvez vos informations personnelles "
                "et celles de votre entreprise."
            ),
        },
    )


# ==================================================
# MODIFICATION DU PROFIL PERSONNEL
# ==================================================
@never_cache
@login_required(login_url="credit:connexion")
@require_http_methods(["GET", "POST"])
@csrf_protect
def proprietaire_profil(request):
    """Affiche et modifie les informations personnelles."""

    return _page_formulaire(
        request,
        classe_formulaire=ProfilProprietaireForm,
        service=modifier_profil_proprietaire,
        rubrique="profil",
        titre="Mon profil",
        description=(
            "Mettez à jour votre nom et votre numéro de téléphone."
        ),
        route="credit:proprietaire_profil",
        message_succes=(
            "Vos informations personnelles ont été enregistrées."
        ),
    )


# ==================================================
# MODIFICATION DES INFORMATIONS DE L'ENTREPRISE
# ==================================================
@never_cache
@login_required(login_url="credit:connexion")
@require_http_methods(["GET", "POST"])
@csrf_protect
def proprietaire_entreprise(request):
    """Affiche et modifie les informations de l'entreprise."""

    return _page_formulaire(
        request,
        classe_formulaire=EntrepriseProprietaireForm,
        service=modifier_entreprise_proprietaire,
        rubrique="entreprise",
        titre="Mon entreprise",
        description=(
            "Mettez à jour les informations "
            "et les coordonnées de votre activité."
        ),
        route="credit:proprietaire_entreprise",
        message_succes=(
            "Les informations de votre entreprise ont été enregistrées."
        ),
    )