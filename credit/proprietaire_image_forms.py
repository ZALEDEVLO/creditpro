from django import forms

from .proprietaire_images import valider_image_proprietaire


class ImageProprietaireForm(forms.Form):
    """Formulaire dédié à l'envoi ou la suppression d'une image."""

    fichier = forms.FileField(
        label="Image",
        required=False,
        validators=[valider_image_proprietaire],
        widget=forms.ClearableFileInput(
            attrs={
                "class": "form-control",
                "accept": "image/jpeg,image/png",
            },
        ),
        help_text=(
            "JPEG ou PNG, 2 Mo maximum, "
            "4 096 pixels maximum sur chaque dimension."
        ),
    )

    supprimer = forms.BooleanField(
        label="Supprimer l’image actuelle",
        required=False,
    )

    def clean(self):
        donnees = super().clean()

        fichier = donnees.get("fichier")
        supprimer = donnees.get("supprimer", False)

        if fichier and supprimer:
            raise forms.ValidationError(
                "Choisissez soit une nouvelle image, "
                "soit la suppression de l’image actuelle."
            )

        if (
            not fichier
            and not supprimer
            and "fichier" not in self.errors
        ):
            raise forms.ValidationError(
                "Sélectionnez une image ou demandez "
                "la suppression de l’image actuelle."
            )

        return donnees