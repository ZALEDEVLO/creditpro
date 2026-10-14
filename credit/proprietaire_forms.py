from django import forms

from .models import Proprietaire


# ==================================================
# PRÉSENTATION COMMUNE DES FORMULAIRES
# ==================================================
class _ProprietaireFormBase(forms.ModelForm):
    """Présentation commune des formulaires du propriétaire."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        for champ in self.fields.values():
            champ.widget.attrs.setdefault(
                "class",
                "form-control",
            )


# ==================================================
# PROFIL PERSONNEL DU PROPRIÉTAIRE
# ==================================================
class ProfilProprietaireForm(_ProprietaireFormBase):
    """Modifie uniquement le nom et le téléphone personnel."""

    class Meta:
        model = Proprietaire

        fields = (
            "nom",
            "telephone",
        )

        widgets = {
            "nom": forms.TextInput(
                attrs={
                    "autocomplete": "name",
                },
            ),
            "telephone": forms.TextInput(
                attrs={
                    "type": "tel",
                    "autocomplete": "tel",
                },
            ),
        }

        error_messages = {
            "nom": {
                "required": "Indiquez votre nom.",
                "max_length": (
                    "Le nom ne doit pas dépasser 150 caractères."
                ),
            },
            "telephone": {
                "max_length": (
                    "Le téléphone ne doit pas dépasser 30 caractères."
                ),
            },
        }


# ==================================================
# INFORMATIONS DE L'ENTREPRISE
# ==================================================
class EntrepriseProprietaireForm(_ProprietaireFormBase):
    """Modifie les informations de contact et d'activité."""

    class Meta:
        model = Proprietaire

        fields = (
            "nom_activite",
            "adresse",
            "email_professionnel",
            "telephone_professionnel",
            "secteur_activite",
            "description_activite",
        )

        widgets = {
            "nom_activite": forms.TextInput(
                attrs={
                    "autocomplete": "organization",
                },
            ),
            "adresse": forms.TextInput(
                attrs={
                    "autocomplete": "street-address",
                },
            ),
            "email_professionnel": forms.EmailInput(
                attrs={
                    "autocomplete": "email",
                },
            ),
            "telephone_professionnel": forms.TextInput(
                attrs={
                    "type": "tel",
                    "inputmode": "tel",
                    "autocomplete": "work tel",
                    "maxlength": 30,
                },
            ),
            "secteur_activite": forms.TextInput(),
            "description_activite": forms.Textarea(
                attrs={
                    "rows": 5,
                    "maxlength": 2000,
                },
            ),
        }

        help_texts = {
            "email_professionnel": (
                "Adresse de contact de l’entreprise. "
                "Elle ne remplace pas votre email de connexion."
            ),
            "telephone_professionnel": (
                "Numéro de contact de l’entreprise, facultatif. "
                "Il est indépendant de votre téléphone personnel."
            ),
            "description_activite": (
                "Présentez votre activité en 2 000 caractères maximum."
            ),
        }

        error_messages = {
            "email_professionnel": {
                "invalid": "Saisissez une adresse email valide.",
            },
            "telephone_professionnel": {
                "max_length": (
                    "Le téléphone professionnel ne doit pas dépasser "
                    "30 caractères."
                ),
            },
            "description_activite": {
                "max_length": (
                    "La description ne doit pas dépasser "
                    "2 000 caractères."
                ),
            },
        }

    def clean_email_professionnel(self):
        return (
            self.cleaned_data.get("email_professionnel") or ""
        ).strip().lower()

    def clean_telephone_professionnel(self):
        return (
            self.cleaned_data.get("telephone_professionnel") or ""
        ).strip()