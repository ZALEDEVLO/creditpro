"""
Création du compte et du profil propriétaire.

Ce service :
- valide les données publiques ;
- crée le compte et le profil dans la même transaction ;
- ne vérifie pas l'email ;
- n'envoie pas de code ;
- n'ouvre aucune session.

L'envoi du code sera appelé séparément, après cette création.
"""

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from .inscription_forms import InscriptionProprietaireForm
from .models import Proprietaire


def creer_compte_proprietaire(
    *,
    username,
    email,
    nom,
    telephone,
    password1,
    password2,
    nom_activite="",
    adresse="",
):
    """Retourne un profil créé, dont l'email reste non vérifié."""

    donnees = {
        "username": username,
        "email": email,
        "nom": nom,
        "telephone": telephone,
        "nom_activite": nom_activite,
        "adresse": adresse,
        "password1": password1,
        "password2": password2,
    }

    form = InscriptionProprietaireForm(data=donnees)

    if not form.is_valid():
        raise ValidationError(form.errors.as_data())

    try:
        with transaction.atomic():
            utilisateur = form.save(commit=False)

            # Valeurs imposées côté serveur.
            utilisateur.is_staff = False
            utilisateur.is_superuser = False
            utilisateur.is_active = True
            utilisateur.email = form.cleaned_data["email"]

            utilisateur.full_clean()
            utilisateur.save()

            proprietaire = Proprietaire(
                utilisateur=utilisateur,
                nom=form.cleaned_data["nom"],
                telephone=form.cleaned_data["telephone"],
                email=form.cleaned_data["email"],
                nom_activite=form.cleaned_data["nom_activite"],
                adresse=form.cleaned_data["adresse"],
                actif=True,
                email_verifie_le=None,
            )

            proprietaire.full_clean()
            proprietaire.save()

    except IntegrityError:
        # Peut arriver si deux inscriptions concurrentes
        # utilisent le même identifiant ou la même adresse.
        # La transaction annule alors les créations.
        raise ValidationError(
            "L'inscription n'a pas pu être enregistrée. "
            "Vérifiez vos informations et réessayez.",
            code="conflit_inscription",
        ) from None

    return proprietaire