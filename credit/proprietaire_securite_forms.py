from django.contrib.auth.forms import PasswordChangeForm


class ChangementMotDePasseProprietaireForm(PasswordChangeForm):
    """Change le mot de passe en conservant les validations de Django."""

    error_messages = {
        **PasswordChangeForm.error_messages,
        "password_incorrect": (
            "Votre mot de passe actuel est incorrect."
        ),
        "password_mismatch": (
            "Les deux nouveaux mots de passe ne correspondent pas."
        ),
    }

    def __init__(self, user, *args, **kwargs):
        super().__init__(user, *args, **kwargs)

        self.fields["old_password"].label = "Mot de passe actuel"
        self.fields["new_password1"].label = "Nouveau mot de passe"
        self.fields["new_password2"].label = (
            "Confirmer le nouveau mot de passe"
        )

        for nom, champ in self.fields.items():
            champ.widget.attrs["class"] = "form-control"
            champ.widget.attrs["autocomplete"] = (
                "current-password"
                if nom == "old_password"
                else "new-password"
            )
            champ.widget.render_value = False
            champ.error_messages["required"] = (
                "Ce champ est obligatoire."
            )

    def clean(self):
        donnees = super().clean()

        ancien = donnees.get("old_password")
        nouveau = donnees.get("new_password1")
        confirmation = donnees.get("new_password2")

        if (
            ancien
            and nouveau
            and confirmation
            and nouveau == confirmation
            and nouveau == ancien
        ):
            self.add_error(
                "new_password2",
                "Choisissez un mot de passe différent du mot de passe actuel.",
            )

        return donnees