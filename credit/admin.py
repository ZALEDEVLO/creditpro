from django import forms
from django.contrib import admin
from django.core.exceptions import ValidationError

from .models import Proprietaire


# ==================================================
# IDENTITÉ DE L'ADMINISTRATION
# ==================================================
admin.site.site_header = "Administration CréditPro"
admin.site.site_title = "CréditPro"
admin.site.index_title = "Gestion de la plateforme"


# ==================================================
# FORMULAIRE DU PROFIL PROPRIÉTAIRE
# ==================================================
class ProprietaireAdminForm(forms.ModelForm):
    class Meta:
        model = Proprietaire
        fields = "__all__"

    def clean_utilisateur(self):
        utilisateur = self.cleaned_data["utilisateur"]

        if utilisateur.is_staff or utilisateur.is_superuser:
            raise ValidationError(
                "Sélectionnez un compte propriétaire sans accès "
                "à l'administration."
            )

        if Proprietaire.objects.filter(
            utilisateur=utilisateur,
        ).exclude(
            pk=self.instance.pk,
        ).exists():
            raise ValidationError(
                "Ce compte possède déjà un profil propriétaire."
            )

        return utilisateur


# ==================================================
# ADMINISTRATION DES PROPRIÉTAIRES
# ==================================================
@admin.register(Proprietaire)
class ProprietaireAdmin(admin.ModelAdmin):
    form = ProprietaireAdminForm

    list_display = (
        "nom",
        "utilisateur",
        "nom_activite",
        "telephone",
        "actif",
        "compte_actif",
        "cree_le",
    )
    list_display_links = (
        "nom",
        "utilisateur",
    )

    list_filter = (
        "actif",
        "utilisateur__is_active",
    )
    search_fields = (
        "nom",
        "nom_activite",
        "telephone",
        "utilisateur__username",
        "utilisateur__email",
    )

    list_select_related = ("utilisateur",)
    ordering = ("nom", "pk")
    list_per_page = 25

    readonly_fields = (
        "cree_le",
        "modifie_le",
    )

    fieldsets = (
        (
            "Compte de connexion",
            {
                "fields": ("utilisateur",),
                "description": (
                    "Créez d'abord le compte dans la rubrique "
                    "Utilisateurs, sans statut équipe ni superutilisateur."
                ),
            },
        ),
        (
            "Informations du propriétaire",
            {
                "fields": (
                    "nom",
                    "telephone",
                    "nom_activite",
                    "adresse",
                ),
            },
        ),
        (
            "Accès à l'application",
            {
                "fields": ("actif",),
                "description": (
                    "Décochez cette case pour suspendre l'espace "
                    "propriétaire sans supprimer son historique."
                ),
            },
        ),
        (
            "Dates",
            {
                "fields": (
                    "cree_le",
                    "modifie_le",
                ),
            },
        ),
    )

    # Aucune action de suppression ou modification en masse.
    actions = None

    @admin.display(
        boolean=True,
        description="Compte actif",
        ordering="utilisateur__is_active",
    )
    def compte_actif(self, obj):
        return obj.utilisateur.is_active

    def get_readonly_fields(self, request, obj=None):
        champs = super().get_readonly_fields(request, obj)

        if obj is not None:
            # Empêche de rattacher un espace existant à un autre compte.
            return (*champs, "utilisateur")

        return champs

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "utilisateur":
            User = db_field.remote_field.model

            kwargs["queryset"] = User.objects.filter(
                is_staff=False,
                is_superuser=False,
                profil_proprietaire__isnull=True,
            ).order_by("pk")

        return super().formfield_for_foreignkey(
            db_field,
            request,
            **kwargs,
        )

    def _administrateur_autorise(self, request):
        utilisateur = request.user

        return (
            utilisateur.is_authenticated
            and utilisateur.is_active
            and utilisateur.is_staff
            and utilisateur.is_superuser
        )

    def has_module_permission(self, request):
        return self._administrateur_autorise(request)

    def has_view_permission(self, request, obj=None):
        return self._administrateur_autorise(request)

    def has_add_permission(self, request):
        return self._administrateur_autorise(request)

    def has_change_permission(self, request, obj=None):
        return self._administrateur_autorise(request)

    def has_delete_permission(self, request, obj=None):
        # Suspendre le profil plutôt que le supprimer.
        return False