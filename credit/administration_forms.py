from django import forms

from .models import Proprietaire


# ==================================================
# MODIFICATION DU PROFIL D'UN PROPRIÉTAIRE
# ==================================================
class ProprietaireModificationAdministrationForm(forms.ModelForm):
    """Modification des informations métier, sans changer les accès."""

    class Meta:
        model = Proprietaire

        fields = [
            "nom",
            "nom_activite",
            "telephone",
            "adresse",
        ]

        labels = {
            "nom": "Nom du propriétaire",
            "nom_activite": "Nom de l'activité",
            "telephone": "Téléphone",
            "adresse": "Adresse",
        }

        widgets = {
            "nom": forms.TextInput(
                attrs={
                    "class": "admin-input",
                    "autocomplete": "name",
                    "placeholder": "Nom du propriétaire",
                },
            ),
            "nom_activite": forms.TextInput(
                attrs={
                    "class": "admin-input",
                    "placeholder": "Nom de la boutique ou de l'activité",
                },
            ),
            "telephone": forms.TextInput(
                attrs={
                    "class": "admin-input",
                    "type": "tel",
                    "autocomplete": "tel",
                    "placeholder": "Numéro de téléphone",
                },
            ),
            "adresse": forms.TextInput(
                attrs={
                    "class": "admin-input",
                    "autocomplete": "street-address",
                    "placeholder": "Adresse de l'activité",
                },
            ),
        }

        error_messages = {
            "nom": {
                "required": "Saisissez le nom du propriétaire.",
                "max_length": "Le nom ne peut pas dépasser 150 caractères.",
            },
            "nom_activite": {
                "max_length": (
                    "Le nom de l'activité ne peut pas dépasser "
                    "150 caractères."
                ),
            },
            "telephone": {
                "max_length": (
                    "Le téléphone ne peut pas dépasser 30 caractères."
                ),
            },
            "adresse": {
                "max_length": (
                    "L'adresse ne peut pas dépasser 255 caractères."
                ),
            },
        }


# ==================================================
# CONFIRMATION D'UN CHANGEMENT D'ÉTAT DE L'ESPACE
# ==================================================
class ProprietaireEtatAdministrationForm(forms.Form):
    """Confirmation explicite d'une suspension ou d'une réactivation."""

    action = forms.ChoiceField(
        choices=[
            ("suspendre", "Suspendre l'espace"),
            ("reactiver", "Réactiver l'espace"),
        ],
        widget=forms.HiddenInput(),
        error_messages={
            "required": "L'action à effectuer est manquante.",
            "invalid_choice": "Cette action n'est pas autorisée.",
        },
    )

    motif = forms.CharField(
        label="Motif",
        required=True,
        strip=True,
        max_length=1000,
        widget=forms.Textarea(
            attrs={
                "class": "admin-input",
                "rows": 4,
                "placeholder": (
                    "Expliquez le motif de la suspension "
                    "ou de la réactivation."
                ),
            },
        ),
        error_messages={
            "required": "Indiquez le motif de cette action.",
            "max_length": (
                "Le motif ne peut pas dépasser 1 000 caractères."
            ),
        },
    )

    confirmation = forms.BooleanField(
        label="Je confirme cette action sur l'espace du propriétaire.",
        required=True,
        error_messages={
            "required": (
                "Vous devez confirmer l'action avant de continuer."
            ),
        },
    )