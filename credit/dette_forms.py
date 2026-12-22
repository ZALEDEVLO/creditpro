from django import forms

from .models import Client, Dette


class DetteClientForm(forms.ModelForm):
    """Formulaire de création d'une dette client."""

    class Meta:
        model = Dette

        fields = [
            "client",
            "date",
            "date_echeance",
            "montant",
            "description",
            "note_interne",
        ]

        labels = {
            "client": "Client",
            "date": "Date de la dette",
            "date_echeance": "Date d’échéance (facultative)",
            "montant": "Montant initial (FCFA)",
            "description": "Description",
            "note_interne": "Note interne",
        }

        widgets = {
            "client": forms.Select(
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
                    "placeholder": "Objet de la dette",
                },
            ),
            "note_interne": forms.Textarea(
                attrs={
                    "class": "form-control",
                    "rows": 3,
                    "placeholder": "Informations internes facultatives",
                },
            ),
        }

    def __init__(self, *args, proprietaire, **kwargs):
        super().__init__(*args, **kwargs)

        # Ne propose que les clients actifs de cet espace.
        self.fields["client"].queryset = (
            Client.objects.filter(
                proprietaire=proprietaire,
                actif=True,
            )
            .order_by("nom", "pk")
        )

        self.fields["client"].empty_label = (
            "Sélectionnez un client"
        )

        self.fields["date"].input_formats = ["%Y-%m-%d"]
        self.fields["date_echeance"].input_formats = ["%Y-%m-%d"]
