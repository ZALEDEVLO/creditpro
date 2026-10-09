from django import forms

from .models import Fournisseur


class FournisseurForm(forms.ModelForm):
    """Création et modification des coordonnées d'un fournisseur."""

    class Meta:
        model = Fournisseur

        # Le propriétaire et le statut actif ne sont pas éditables ici.
        fields = (
            "nom",
            "telephone",
            "adresse",
            "note_interne",
        )

        labels = {
            "nom": "Nom du fournisseur",
            "telephone": "Téléphone",
            "adresse": "Adresse",
            "note_interne": "Note interne",
        }

        widgets = {
            "nom": forms.TextInput(attrs={
                "autocomplete": "name",
                "placeholder": "Exemple : Entreprise Diop",
            }),
            "telephone": forms.TextInput(attrs={
                "type": "tel",
                "autocomplete": "tel",
                "placeholder": "Exemple : 771234567",
            }),
            "adresse": forms.TextInput(attrs={
                "autocomplete": "street-address",
                "placeholder": "Adresse du fournisseur",
            }),
            "note_interne": forms.Textarea(attrs={
                "rows": 3,
                "placeholder": "Informations complémentaires",
            }),
        }

        error_messages = {
            "nom": {
                "required": "Saisissez le nom du fournisseur.",
                "max_length": (
                    "Le nom ne doit pas dépasser 150 caractères."
                ),
            },
            "telephone": {
                "required": "Saisissez le téléphone du fournisseur.",
                "max_length": (
                    "Le téléphone ne doit pas dépasser 30 caractères."
                ),
            },
            "adresse": {
                "max_length": (
                    "L'adresse ne doit pas dépasser 255 caractères."
                ),
            },
        }