from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import UserCreationForm

from .models import Proprietaire


class InscriptionProprietaireForm(UserCreationForm):
    """Informations publiques nécessaires à l'inscription."""

    nom = forms.CharField(
        label="Nom du propriétaire",
        max_length=150,
        error_messages={
            "required": "Saisissez votre nom.",
        },
    )

    telephone = forms.CharField(
        label="Téléphone",
        max_length=30,
        widget=forms.TextInput(attrs={
            "type": "tel",
            "autocomplete": "tel",
        }),
        error_messages={
            "required": "Saisissez votre téléphone.",
        },
    )

    email = forms.EmailField(
        label="Adresse email",
        max_length=254,
        widget=forms.EmailInput(attrs={
            "autocomplete": "email",
        }),
        error_messages={
            "required": "Saisissez votre adresse email.",
            "invalid": "Saisissez une adresse email valide.",
        },
    )

    nom_activite = forms.CharField(
        label="Nom de l'activité",
        max_length=150,
        required=False,
    )

    adresse = forms.CharField(
        label="Adresse",
        max_length=255,
        required=False,
    )

    class Meta:
        model = get_user_model()
        fields = (
            "username",
            "email",
            "nom",
            "telephone",
            "nom_activite",
            "adresse",
            "password1",
            "password2",
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields["username"].label = "Nom d'utilisateur"
        self.fields["username"].widget.attrs.update({
            "autocomplete": "username",
        })

        self.fields["password1"].label = "Mot de passe"
        self.fields["password1"].widget.attrs.update({
            "autocomplete": "new-password",
        })

        self.fields["password2"].label = "Confirmer le mot de passe"
        self.fields["password2"].widget.attrs.update({
            "autocomplete": "new-password",
        })

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()

        if Proprietaire.objects.filter(
            email__iexact=email,
        ).exists():
            raise forms.ValidationError(
                "Cette adresse ne peut pas être utilisée "
                "pour une nouvelle inscription.",
                code="email_indisponible",
            )

        return email