from django import forms

from .models import DetteFournisseur, ReglementFournisseur


class ChoixDetteFournisseurField(forms.ModelChoiceField):
    """Affiche le numéro de dette et le nom du fournisseur."""

    def label_from_instance(self, dette):
        return f"{dette.numero} — {dette.fournisseur.nom}"


class ReglementFournisseurForm(forms.ModelForm):
    """Formulaire d'enregistrement d'un règlement fournisseur."""

    dette = ChoixDetteFournisseurField(
        label="Dette fournisseur",
        queryset=DetteFournisseur.objects.none(),
        empty_label="Sélectionnez une dette",
        widget=forms.Select(
            attrs={
                "class": "form-control",
            },
        ),
    )

    class Meta:
        model = ReglementFournisseur

        fields = [
            "dette",
            "date_paiement",
            "montant",
            "mode_paiement",
            "reference",
            "note_interne",
        ]

        labels = {
            "date_paiement": "Date du règlement",
            "montant": "Montant versé (FCFA)",
            "mode_paiement": "Mode de paiement",
            "reference": "Référence",
            "note_interne": "Note interne",
        }

        widgets = {
            "date_paiement": forms.DateInput(
                format="%Y-%m-%d",
                attrs={
                    "type": "date",
                    "class": "form-control",
                },
            ),
            "montant": forms.NumberInput(
                attrs={
                    "class": "form-control",
                    "min": "1",
                    "step": "1",
                    "placeholder": "Exemple : 50000",
                },
            ),
            "mode_paiement": forms.Select(
                attrs={
                    "class": "form-control",
                },
            ),
            "reference": forms.TextInput(
                attrs={
                    "class": "form-control",
                    "placeholder": "Référence facultative",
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

        # Une dette reste payable même si la fiche est inactive.
        self.fields["dette"].queryset = (
            DetteFournisseur.objects.filter(
                fournisseur__proprietaire=proprietaire,
            )
            .select_related("fournisseur")
            .order_by("-date", "-pk")
        )

        self.fields["date_paiement"].input_formats = [
            "%Y-%m-%d",
        ]

    def clean(self):
        cleaned_data = super().clean()

        dette = cleaned_data.get("dette")
        montant = cleaned_data.get("montant")

        if dette is None or montant is None:
            return cleaned_data

        solde = dette.solde

        if solde <= 0:
            self.add_error(
                "dette",
                "Cette dette ne possède plus de solde à payer.",
            )
        elif montant > solde:
            solde_affiche = f"{solde:,.0f}".replace(",", " ")

            self.add_error(
                "montant",
                "Le montant versé ne peut pas dépasser "
                f"le solde restant de {solde_affiche} FCFA.",
            )

        return cleaned_data


class AnnulationReglementFournisseurForm(forms.Form):
    """Demande un motif avant d'annuler un règlement fournisseur."""

    motif_annulation = forms.CharField(
        label="Motif de l'annulation",
        required=True,
        min_length=3,
        max_length=2000,
        strip=True,
        widget=forms.Textarea(
            attrs={
                "class": "form-control",
                "rows": 4,
                "placeholder": (
                    "Expliquez pourquoi ce règlement "
                    "fournisseur doit être annulé."
                ),
            },
        ),
    )