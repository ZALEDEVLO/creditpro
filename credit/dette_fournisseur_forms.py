from django import forms

from .models import DetteFournisseur, Fournisseur


class DetteFournisseurForm(forms.ModelForm):
    """Formulaire de création d'une dette fournisseur."""

    class Meta:
        model = DetteFournisseur

        fields = [
            "fournisseur",
            "date",
            "date_echeance",
            "montant",
            "description",
            "note_interne",
        ]

        labels = {
            "fournisseur": "Fournisseur",
            "date": "Date de la dette",
            "date_echeance": "Date d’échéance (facultative)",
            "montant": "Montant initial (FCFA)",
            "description": "Description",
            "note_interne": "Note interne",
        }

        widgets = {
            "fournisseur": forms.Select(
                attrs={
                    "class": "form-control",
                },
            ),
            "date": forms.DateInput(
                format="%Y-%m-%d",
                attrs={
                    "type": "date",
                    "class": "form-control",
                },
            ),
            "date_echeance": forms.DateInput(
                format="%Y-%m-%d", attrs={"type": "date", "class": "form-control"},
            ),
            "montant": forms.NumberInput(
                attrs={
                    "class": "form-control",
                    "min": "1",
                    "step": "1",
                    "placeholder": "Exemple : 150000",
                },
            ),
            "description": forms.Textarea(
                attrs={
                    "class": "form-control",
                    "rows": 3,
                    "placeholder": (
                        "Exemple : achat de marchandises à crédit"
                    ),
                },
            ),
            "note_interne": forms.Textarea(
                attrs={
                    "class": "form-control",
                    "rows": 3,
                    "placeholder": (
                        "Informations internes facultatives"
                    ),
                },
            ),
        }

    def __init__(self, *args, proprietaire, **kwargs):
        super().__init__(*args, **kwargs)

        # Ce queryset limite les choix affichés et valide le POST.
        self.fields["fournisseur"].queryset = (
            Fournisseur.objects.filter(
                proprietaire=proprietaire,
                actif=True,
            )
            .order_by("nom", "pk")
        )

        self.fields["fournisseur"].empty_label = (
            "Sélectionnez un fournisseur"
        )

        self.fields["fournisseur"].error_messages.update(
            {
                "required": "Sélectionnez un fournisseur.",
                "invalid_choice": (
                    "Sélectionnez un fournisseur actif "
                    "de votre espace."
                ),
            }
        )

        self.fields["date"].input_formats = ["%Y-%m-%d"]
        self.fields["date_echeance"].input_formats = ["%Y-%m-%d"]

    def clean_montant(self):
        """Exige un montant entier d'au moins 1 FCFA."""

        montant = self.cleaned_data["montant"]

        if montant < 1:
            raise forms.ValidationError(
                "Le montant initial doit être d'au moins 1 FCFA.",
                code="montant_trop_faible",
            )

        if montant != int(montant):
            raise forms.ValidationError(
                "Le montant doit être un nombre entier de FCFA.",
                code="montant_non_entier",
            )

        return montant
