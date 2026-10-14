from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils.crypto import constant_time_compare
from django.views.decorators.debug import sensitive_variables

from .proprietaire_securite_forms import (
    ChangementMotDePasseProprietaireForm,
)
from .proprietaire_services import (
    _proprietaire_profil_verrouille,
)


@transaction.atomic
@sensitive_variables("donnees", "formulaire")
def changer_mot_de_passe_proprietaire(*, request, donnees):
    """Change uniquement le mot de passe du propriétaire autorisé."""

    proprietaire = _proprietaire_profil_verrouille(
        request,
    )

    # Le contrôle commun a déjà verrouillé le propriétaire,
    # puis l'utilisateur. Relire ce dernier dans la transaction.
    utilisateur = (
        get_user_model().objects
        .select_for_update()
        .get(pk=proprietaire.utilisateur_id)
    )

    # Refuse une requête dont l'utilisateur chargé en mémoire
    # possède une ancienne version du mot de passe.
    if not constant_time_compare(
        request.user.get_session_auth_hash(),
        utilisateur.get_session_auth_hash(),
    ):
        raise PermissionDenied(
            "Votre session n'est plus valable. Reconnectez-vous."
        )

    formulaire = ChangementMotDePasseProprietaireForm(
        user=utilisateur,
        data=donnees,
    )

    if not formulaire.is_valid():
        raise ValidationError(
            formulaire.errors.as_data(),
        )

    utilisateur_modifie = formulaire.save(
        commit=False,
    )

    utilisateur_modifie.save(
        update_fields=["password"],
    )

    return utilisateur_modifie