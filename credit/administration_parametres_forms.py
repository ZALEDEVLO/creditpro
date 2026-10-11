from django import forms

from .models import ParametresPlateforme


# ==================================================
# FORMULAIRE DES PARAMÈTRES GÉNÉRAUX
# ==================================================
class ParametresGenerauxAdministrationForm(forms.ModelForm):
    """Modification des informations générales de la plateforme."""

    class Meta:
        model = ParametresPlateforme

        fields = [
            "nom_plateforme",
            "organisation",
            "email_contact",
            "couleur_principale",
        ]

        labels = {
            "nom_plateforme": "Nom de la plateforme",
            "organisation": "Organisation",
            "email_contact": "E-mail de contact",
            "couleur_principale": "Couleur principale",
        }

        widgets = {
            "nom_plateforme": forms.TextInput(
                attrs={
                    "class": "parametres-input",
                    "placeholder": "CréditPro",
                    "autocomplete": "off",
                },
            ),
            "organisation": forms.TextInput(
                attrs={
                    "class": "parametres-input",
                    "placeholder": "Nom de votre organisation",
                    "autocomplete": "organization",
                },
            ),
            "email_contact": forms.EmailInput(
                attrs={
                    "class": "parametres-input",
                    "placeholder": "contact@votre-domaine.com",
                    "autocomplete": "email",
                },
            ),
            "couleur_principale": forms.TextInput(
                attrs={
                    "class": "parametres-input parametres-input-couleur",
                    "placeholder": "#10B981",
                    "maxlength": "7",
                    "spellcheck": "false",
                    "autocomplete": "off",
                },
            ),
        }

        help_texts = {
            "email_contact": (
                "Adresse de contact affichable dans l'application. "
                "Elle ne configure pas le serveur d'envoi des e-mails."
            ),
            "couleur_principale": (
                "Utilisez une couleur hexadécimale à six caractères, "
                "précédée de #. Exemple : #10B981."
            ),
        }

        error_messages = {
            "nom_plateforme": {
                "required": "Le nom de la plateforme est obligatoire.",
                "max_length": (
                    "Le nom de la plateforme ne peut pas dépasser "
                    "100 caractères."
                ),
            },
            "organisation": {
                "max_length": (
                    "Le nom de l'organisation ne peut pas dépasser "
                    "150 caractères."
                ),
            },
            "email_contact": {
                "invalid": "Saisissez une adresse e-mail valide.",
            },
        }

    def clean_nom_plateforme(self):
        nom = self.cleaned_data["nom_plateforme"].strip()

        if not nom:
            raise forms.ValidationError(
                "Le nom de la plateforme est obligatoire."
            )

        return nom

    def clean_organisation(self):
        return self.cleaned_data.get("organisation", "").strip()

    def clean_email_contact(self):
        return (
            self.cleaned_data.get("email_contact", "")
            .strip()
            .lower()
        )

    def clean_couleur_principale(self):
        return (
            self.cleaned_data["couleur_principale"]
            .strip()
            .upper()
        )
# ==================================================
# FORMULAIRE DES NOTIFICATIONS ADMINISTRATIVES
# ==================================================
class ParametresNotificationsAdministrationForm(forms.ModelForm):
    """Modification des préférences générales et des événements."""

    # Ordre d'affichage du tableau validé.
    EVENEMENTS = (
        (
            "Nouveau propriétaire",
            "notif_nouveau_proprietaire_admin",
            "notif_nouveau_proprietaire_email",
        ),
        (
            "Suspension ou réactivation",
            "notif_etat_proprietaire_admin",
            "notif_etat_proprietaire_email",
        ),
        (
            "Abonnement bientôt expiré",
            "notif_abonnement_echeance_admin",
            "notif_abonnement_echeance_email",
        ),
        (
            "Paiement confirmé",
            "notif_paiement_confirme_admin",
            "notif_paiement_confirme_email",
        ),
        (
            "Paiement échoué",
            "notif_paiement_echoue_admin",
            "notif_paiement_echoue_email",
        ),
        (
            "Nouvel administrateur",
            "notif_nouvel_administrateur_admin",
            "notif_nouvel_administrateur_email",
        ),
        (
            "Alerte de sécurité",
            "notif_securite_admin",
            "notif_securite_email",
        ),
    )

    class Meta:
        model = ParametresPlateforme

        # L'adresse est placée après les interrupteurs afin que
        # leur valeur soit disponible lors de sa validation.
        fields = [
            "alertes_administratives_activees",
            "rappels_echeance_actives",
            "notif_nouveau_proprietaire_admin",
            "notif_nouveau_proprietaire_email",
            "notif_etat_proprietaire_admin",
            "notif_etat_proprietaire_email",
            "notif_abonnement_echeance_admin",
            "notif_abonnement_echeance_email",
            "notif_paiement_confirme_admin",
            "notif_paiement_confirme_email",
            "notif_paiement_echoue_admin",
            "notif_paiement_echoue_email",
            "notif_nouvel_administrateur_admin",
            "notif_nouvel_administrateur_email",
            "notif_securite_admin",
            "notif_securite_email",
            "email_notifications",
        ]

        labels = {
            "alertes_administratives_activees": (
                "Recevoir les alertes administratives"
            ),
            "rappels_echeance_actives": (
                "Recevoir les rappels d'échéance des abonnements"
            ),
            "email_notifications": (
                "Adresse destinataire des notifications"
            ),
        }

        widgets = {
            "email_notifications": forms.EmailInput(
                attrs={
                    "class": "parametres-input",
                    "placeholder": "administration@votre-domaine.com",
                    "autocomplete": "email",
                },
            ),
        }

        help_texts = {
            "alertes_administratives_activees": (
                "Préférence générale pour les alertes administratives."
            ),
            "rappels_echeance_actives": (
                "Préférence générale pour les rappels "
                "d'échéance des abonnements."
            ),
            "email_notifications": (
                "Adresse obligatoire si une préférence générale "
                "ou un événement par e-mail est activé."
            ),
        }

        error_messages = {
            "email_notifications": {
                "invalid": (
                    "Saisissez une adresse e-mail valide."
                ),
                "max_length": (
                    "L'adresse e-mail ne peut pas dépasser "
                    "254 caractères."
                ),
            },
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # Appliquer le même style à tous les interrupteurs.
        for nom_champ in self.Meta.fields:
            if nom_champ == "email_notifications":
                continue

            champ = self.fields[nom_champ]
            champ.required = False
            champ.widget.attrs.update({
                "class": "parametres-interrupteur-input",
            })

        # Chaque interrupteur du tableau reçoit un libellé
        # explicite pour identifier l'événement et son canal.
        for libelle, champ_admin, champ_email in self.EVENEMENTS:
            self.fields[champ_admin].label = (
                f"{libelle} — dans l'administration"
            )

            self.fields[champ_email].label = (
                f"{libelle} — par e-mail"
            )

            self.fields[champ_admin].widget.attrs.update({
                "aria-label": self.fields[champ_admin].label,
            })

            self.fields[champ_email].widget.attrs.update({
                "aria-label": self.fields[champ_email].label,
            })

    def clean_email_notifications(self):
        email = (
            self.cleaned_data.get("email_notifications", "")
            .strip()
            .lower()
        )

        preferences_generales_actives = (
            self.cleaned_data.get(
                "alertes_administratives_activees",
                False,
            )
            or self.cleaned_data.get(
                "rappels_echeance_actives",
                False,
            )
        )

        evenements_email_actifs = any(
            self.cleaned_data.get(nom_champ, False)
            for nom_champ in (
                ParametresPlateforme.CHAMPS_EVENEMENTS_EMAIL
            )
        )

        if (
            preferences_generales_actives
            or evenements_email_actifs
        ) and not email:
            raise forms.ValidationError(
                "Indiquez une adresse destinataire lorsqu'une "
                "préférence générale ou un événement par e-mail "
                "est activé."
            )

        return email

    @property
    def evenements(self):
        """Prépare les sept lignes du tableau pour le template."""
        return [
            {
                "libelle": libelle,
                "champ_admin": self[champ_admin],
                "champ_email": self[champ_email],
            }
            for libelle, champ_admin, champ_email in self.EVENEMENTS
        ]