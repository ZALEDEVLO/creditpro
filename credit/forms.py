from decimal import Decimal

from django import forms
from django.utils import timezone

from .models import ModePaiement, Paiement, ReglementFournisseur


class MouvementFinancierForm(forms.Form):
    """Champs communs aux encaissements et règlements."""

    montant = forms.DecimalField(
        label="Montant (FCFA)",
        min_value=Decimal("1"),
        max_digits=14,
        decimal_places=0,
        widget=forms.NumberInput(attrs={
            "min": "1",
            "step": "1",
            "placeholder": "Exemple : 25000",
        }),
        error_messages={
            "required": "Saisissez le montant.",
            "invalid": "Saisissez un montant numérique valide.",
            "min_value": "Le montant doit être supérieur à zéro.",
            "max_decimal_places": "Saisissez un montant entier en FCFA.",
            "max_digits": "Le montant dépasse la limite autorisée.",
            "max_whole_digits": "Le montant dépasse la limite autorisée.",
        },
    )

    date_paiement = forms.DateField(
        label="Date du paiement",
        initial=timezone.localdate,
        input_formats=["%Y-%m-%d", "%d/%m/%Y"],
        widget=forms.DateInput(
            format="%Y-%m-%d",
            attrs={"type": "date"},
        ),
        error_messages={
            "required": "Indiquez la date du paiement.",
            "invalid": "Saisissez une date valide.",
        },
    )

    mode_paiement = forms.ChoiceField(
        label="Mode de paiement",
        choices=ModePaiement.choices,
        initial=ModePaiement.ESPECES,
        error_messages={
            "required": "Sélectionnez un mode de paiement.",
            "invalid_choice": "Ce mode de paiement n'est pas autorisé.",
        },
    )

    reference = forms.CharField(
        label="Référence",
        required=False,
        widget=forms.TextInput(attrs={
            "placeholder": "Référence du virement ou de la transaction",
        }),
    )

    note_interne = forms.CharField(
        label="Note interne",
        required=False,
        widget=forms.Textarea(attrs={
            "rows": 3,
            "placeholder": "Informations complémentaires",
        }),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # Reprend la limite exacte du modèle concerné.
        champ_reference = self.modele_mouvement._meta.get_field(
            "reference"
        )
        limite = champ_reference.max_length

        if limite:
            self.fields["reference"] = forms.CharField(
                label="Référence",
                required=False,
                max_length=limite,
                widget=forms.TextInput(attrs={
                    "placeholder": (
                        "Référence du virement ou de la transaction"
                    ),
                }),
            )


class EncaissementForm(MouvementFinancierForm):
    """Saisie d'un versement reçu d'un client."""

    modele_mouvement = Paiement


class ReglementFournisseurForm(MouvementFinancierForm):
    """Saisie d'un versement effectué à un fournisseur."""

    modele_mouvement = ReglementFournisseur


class AnnulationMouvementForm(forms.Form):
    """Motif obligatoire avant l'annulation d'un mouvement."""

    motif_annulation = forms.CharField(
        label="Motif de l'annulation",
        strip=True,
        widget=forms.Textarea(attrs={
            "rows": 3,
            "placeholder": "Expliquez pourquoi ce mouvement est annulé",
        }),
        error_messages={
            "required": "Le motif d'annulation est obligatoire.",
        },
    )