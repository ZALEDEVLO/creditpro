from django import forms

from .models import ZERO, Dette, Paiement


# ==================================================
# CHOIX D'UNE DETTE CLIENT
# ==================================================
class ChoixDetteClientField(forms.ModelChoiceField):
    """Affiche le numéro de dette et le nom du client."""

    def label_from_instance(self, dette):
        return f"{dette.numero} — {dette.client.nom}"


# ==================================================
# ENREGISTREMENT D'UN ENCAISSEMENT CLIENT
# ==================================================
class EncaissementClientForm(forms.ModelForm):
    """Formulaire d'enregistrement d'un encaissement client."""

    dette = ChoixDetteClientField(
        label="Dette client",
        queryset=Dette.objects.none(),
        empty_label="Sélectionnez une dette",
        widget=forms.Select(
            attrs={
                "class": "form-control",
            },
        ),
        error_messages={
            "required": "Sélectionnez une dette.",
            "invalid_choice": (
                "Sélectionnez une dette disponible dans votre espace."
            ),
        },
    )

    class Meta:
        model = Paiement

        # Le statut, le motif et la date d'annulation
        # ne sont pas éditables dans ce formulaire.
        fields = [
            "dette",
            "date_paiement",
            "montant",
            "mode_paiement",
            "reference",
            "note_interne",
        ]

        labels = {
            "date_paiement": "Date de l'encaissement",
            "montant": "Montant reçu (FCFA)",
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

        error_messages = {
            "date_paiement": {
                "required": "Saisissez la date de l'encaissement.",
                "invalid": "Saisissez une date valide.",
            },
            "montant": {
                "required": "Saisissez le montant reçu.",
                "invalid": "Saisissez un montant valide.",
                "min_value": (
                    "Le montant reçu doit être d'au moins 1 FCFA."
                ),
                "max_decimal_places": (
                    "Le montant doit être indiqué sans décimales."
                ),
                "max_digits": (
                    "Le montant ne peut pas dépasser 14 chiffres."
                ),
                "max_whole_digits": (
                    "Le montant ne peut pas dépasser 14 chiffres."
                ),
            },
            "mode_paiement": {
                "required": "Sélectionnez un mode de paiement.",
                "invalid_choice": (
                    "Sélectionnez un mode de paiement valide."
                ),
            },
            "reference": {
                "max_length": (
                    "La référence ne doit pas dépasser 100 caractères."
                ),
            },
        }

    def __init__(self, *args, proprietaire, **kwargs):
        super().__init__(*args, **kwargs)

        # Une dette reste payable même si la fiche client
        # est inactive.
        self.fields["dette"].queryset = (
            Dette.objects.filter(
                client__proprietaire=proprietaire,
            )
            .select_related("client")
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

        # Contrôle pour le retour utilisateur.
        # Le service recalcule aussi le solde avant l'enregistrement.
        solde = dette.solde

        if solde <= ZERO:
            self.add_error(
                "dette",
                "Cette dette ne possède plus de solde à encaisser.",
            )

        elif montant > solde:
            solde_affiche = f"{solde:,.0f}".replace(",", " ")

            self.add_error(
                "montant",
                "Le montant reçu ne peut pas dépasser "
                f"le solde restant de {solde_affiche} FCFA.",
            )

        return cleaned_data


# ==================================================
# ANNULATION D'UN ENCAISSEMENT
# ==================================================
class AnnulationEncaissementForm(forms.Form):
    """Demande un motif avant d'annuler un encaissement."""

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
                    "Expliquez pourquoi cet encaissement "
                    "doit être annulé."
                ),
            },
        ),
        error_messages={
            "required": "Saisissez le motif de l'annulation.",
            "min_length": (
                "Le motif doit contenir au moins trois caractères."
            ),
            "max_length": (
                "Le motif ne peut pas dépasser 2 000 caractères."
            ),
        },
    )