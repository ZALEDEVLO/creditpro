from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from .models import Proprietaire
from .proprietaire_forms import (
    EntrepriseProprietaireForm,
    ProfilProprietaireForm,
)


def _proprietaire_profil_verrouille(request):
    """Retrouve le propriétaire connecté et contrôle son accès.

    Doit être appelé dans une transaction.

    Ordre des lectures avec verrouillage :
    propriétaire, puis utilisateur.
    """

    utilisateur_requete = getattr(request, "user", None)

    if (
        utilisateur_requete is None
        or not utilisateur_requete.is_authenticated
        or utilisateur_requete.pk is None
        or not hasattr(request, "session")
    ):
        raise PermissionDenied(
            "Reconnectez-vous et validez le code reçu par email."
        )

    try:
        proprietaire = (
            Proprietaire.objects
            .select_for_update()
            .get(
                utilisateur_id=utilisateur_requete.pk,
            )
        )
    except Proprietaire.DoesNotExist:
        raise PermissionDenied(
            "Aucun espace propriétaire n'est associé à ce compte."
        ) from None

    try:
        utilisateur_actuel = (
            get_user_model().objects
            .select_for_update()
            .get(pk=proprietaire.utilisateur_id)
        )
    except get_user_model().DoesNotExist:
        raise PermissionDenied(
            "Cet espace propriétaire est indisponible."
        ) from None

    if (
        not proprietaire.actif
        or not utilisateur_actuel.is_active
    ):
        raise PermissionDenied(
            "Votre accès à cet espace est désactivé."
        )

    if (
        utilisateur_actuel.is_staff
        or utilisateur_actuel.is_superuser
    ):
        raise PermissionDenied(
            "Cet espace propriétaire est indisponible."
        )

    # Réutilise le contrôle existant de la preuve de connexion.
    from .views import _proprietaire_de_la_requete

    proprietaire_autorise = _proprietaire_de_la_requete(
        request,
    )

    if proprietaire_autorise.pk != proprietaire.pk:
        raise PermissionDenied(
            "Cet espace propriétaire est indisponible."
        )

    return proprietaire


def _enregistrer_formulaire(proprietaire, donnees, classe_formulaire):
    """Valide puis sauvegarde uniquement les champs autorisés."""

    formulaire = classe_formulaire(
        data=donnees,
        instance=proprietaire,
    )

    if not formulaire.is_valid():
        raise ValidationError(
            formulaire.errors.as_data(),
        )

    proprietaire_modifie = formulaire.save(
        commit=False,
    )

    proprietaire_modifie.save(
        update_fields=[
            *classe_formulaire.Meta.fields,
            "modifie_le",
        ],
    )

    return proprietaire_modifie


@transaction.atomic
def modifier_profil_proprietaire(*, request, donnees):
    """Modifie les informations personnelles du propriétaire connecté."""

    proprietaire = _proprietaire_profil_verrouille(
        request,
    )

    return _enregistrer_formulaire(
        proprietaire,
        donnees,
        ProfilProprietaireForm,
    )


@transaction.atomic
def modifier_entreprise_proprietaire(*, request, donnees):
    """Modifie les informations de l'entreprise du propriétaire connecté."""

    proprietaire = _proprietaire_profil_verrouille(
        request,
    )

    return _enregistrer_formulaire(
        proprietaire,
        donnees,
        EntrepriseProprietaireForm,
    )