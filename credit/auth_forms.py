from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.core.exceptions import ValidationError

from .models import Proprietaire


class ConnexionProprietaireForm(AuthenticationForm):
    """Valide les identifiants d'un propriétaire autorisé."""

    error_messages = {
        "invalid_login": (
            "Identifiants incorrects ou accès propriétaire indisponible."
        ),
        "inactive": (
            "Identifiants incorrects ou accès propriétaire indisponible."
        ),
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields["username"].label = "Nom d'utilisateur"
        self.fields["username"].widget.attrs.update({
            "autocomplete": "username",
            "autofocus": True,
        })

        self.fields["password"].label = "Mot de passe"
        self.fields["password"].widget.attrs.update({
            "autocomplete": "current-password",
        })

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)

        profil_autorise = Proprietaire.objects.filter(
            utilisateur_id=user.pk,
            actif=True,
        ).exists()

        if user.is_staff or user.is_superuser or not profil_autorise:
            raise ValidationError(
                self.error_messages["invalid_login"],
                code="invalid_login",
            )


class VerificationCodeEmailForm(forms.Form):
    """Recueille le code ; le service assure sa vérification."""

    code = forms.CharField(
        label="Code reçu par email",
        required=False,
        strip=False,
        widget=forms.TextInput(attrs={
            "inputmode": "numeric",
            "autocomplete": "one-time-code",
            "autofocus": True,
            "placeholder": "012345",
        }),
    )