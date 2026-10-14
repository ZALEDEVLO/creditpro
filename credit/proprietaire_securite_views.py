from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_GET, require_POST

from .proprietaire_securite_forms import (
    ChangementMotDePasseProprietaireForm,
)
from .proprietaire_securite_services import (
    changer_mot_de_passe_proprietaire,
)
from .views import (
    CONTEXTE_VERIFICATION,
    _proprietaire_de_la_requete,
)


def _afficher_securite(request, proprietaire, formulaire):
    return render(
        request,
        "credit/proprietaire/securite.html",
        {
            "proprietaire": proprietaire,
            "form_mot_de_passe": formulaire,
        },
    )


def _ajouter_erreurs_service(formulaire, erreur):
    """Reporte les erreurs de la seconde validation sur le formulaire."""

    if hasattr(erreur, "error_dict"):
        for champ, erreurs in erreur.error_dict.items():
            cible = champ if champ in formulaire.fields else None
            formulaire.add_error(cible, erreurs)
    else:
        formulaire.add_error(None, erreur)


@never_cache
@login_required(login_url="credit:connexion")
@require_GET
def proprietaire_securite(request):
    """Affiche les informations de sécurité et le formulaire."""

    proprietaire = _proprietaire_de_la_requete(
        request,
    )

    formulaire = ChangementMotDePasseProprietaireForm(
        user=proprietaire.utilisateur,
    )

    return _afficher_securite(
        request,
        proprietaire,
        formulaire,
    )


@transaction.non_atomic_requests
@sensitive_post_parameters(
    "old_password",
    "new_password1",
    "new_password2",
)
@never_cache
@login_required(login_url="credit:connexion")
@require_POST
@csrf_protect
def proprietaire_changer_mot_de_passe(request):
    """Traite le changement de mot de passe par POST uniquement."""

    proprietaire = _proprietaire_de_la_requete(
        request,
    )

    formulaire = ChangementMotDePasseProprietaireForm(
        user=proprietaire.utilisateur,
        data=request.POST,
    )

    if formulaire.is_valid():
        try:
            utilisateur = changer_mot_de_passe_proprietaire(
                request=request,
                donnees=formulaire.cleaned_data,
            )
        except ValidationError as erreur:
            _ajouter_erreurs_service(
                formulaire,
                erreur,
            )
        else:
            # Le service a terminé sa transaction avant
            # la mise à jour de la session actuelle.
            update_session_auth_hash(
                request,
                utilisateur,
            )
            request.user = utilisateur

            # Une éventuelle ancienne vérification en attente
            # ne doit pas être réutilisée par cette session.
            request.session.pop(
                CONTEXTE_VERIFICATION,
                None,
            )

            # La preuve de connexion existante est conservée.
            # L'email et sa date de vérification n'ont pas changé.
            messages.success(
                request,
                "Votre mot de passe a été modifié avec succès.",
            )

            return redirect(
                "proprietaire_securite:detail",
            )

    proprietaire.refresh_from_db()

    return _afficher_securite(
        request,
        proprietaire,
        formulaire,
    )