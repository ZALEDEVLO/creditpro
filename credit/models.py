from datetime import timedelta
from decimal import Decimal
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import (
    MaxLengthValidator,
    MaxValueValidator,
    MinValueValidator,
    RegexValidator,
)
from django.db import models
from django.db.models import Sum
from django.db.models.functions import Lower
from django.utils import timezone

from .proprietaire_images import (
    chemin_image_proprietaire,
    valider_image_proprietaire,
)


ZERO = Decimal("0")


def expiration_code_email():
    """Expiration initiale proposée : cinq minutes."""
    return timezone.now() + timedelta(minutes=5)


# ==================================================
# PROPRIÉTAIRES DE L'APPLICATION
# ==================================================
class Proprietaire(models.Model):
    """Espace métier lié au compte de connexion d'un propriétaire."""

    utilisateur = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="profil_proprietaire",
        verbose_name="Compte de connexion",
    )

    nom = models.CharField(
        "Nom du propriétaire",
        max_length=150,
    )

    # Transition uniquement : sera obligatoire après adaptation
    # des tests, de l'administration et du parcours d'inscription.
    email = models.EmailField(
        "Adresse email du propriétaire",
        max_length=254,
        null=True,
        blank=True,
    )

    email_verifie_le = models.DateTimeField(
        "Date de vérification de l'email",
        null=True,
        blank=True,
        editable=False,
    )

    # Téléphone personnel du propriétaire.
    telephone = models.CharField(
        "Téléphone",
        max_length=30,
        blank=True,
    )

    nom_activite = models.CharField(
        "Nom de l'activité",
        max_length=150,
        blank=True,
    )

    adresse = models.CharField(
        "Adresse",
        max_length=255,
        blank=True,
    )

    # ==================================================
    # PROFIL ET ENTREPRISE
    # ==================================================
    photo = models.ImageField(
        "Photo du propriétaire",
        upload_to=chemin_image_proprietaire,
        validators=[valider_image_proprietaire],
        blank=True,
    )

    logo = models.ImageField(
        "Logo de l'entreprise",
        upload_to=chemin_image_proprietaire,
        validators=[valider_image_proprietaire],
        blank=True,
    )

    # Email de contact distinct de l'email de connexion.
    email_professionnel = models.EmailField(
        "Email professionnel de l'entreprise",
        max_length=254,
        blank=True,
        default="",
    )

    telephone_professionnel = models.CharField(
        "Téléphone professionnel de l'entreprise",
        max_length=30,
        blank=True,
        default="",
    )

    secteur_activite = models.CharField(
        "Secteur d'activité",
        max_length=150,
        blank=True,
        default="",
    )

    description_activite = models.TextField(
        "Description de l'activité",
        max_length=2000,
        validators=[MaxLengthValidator(2000)],
        blank=True,
        default="",
    )

    actif = models.BooleanField(
        "Espace actif",
        default=True,
    )

    # ==================================================
    # LIMITES D'ENVOI ET DE VÉRIFICATION DES CODES
    # ==================================================
    code_dernier_envoi_le = models.DateTimeField(
        "Dernier envoi réussi d'un code",
        null=True,
        blank=True,
        editable=False,
    )

    codes_fenetre_debut = models.DateTimeField(
        "Début de la fenêtre de limitation",
        null=True,
        blank=True,
        editable=False,
    )

    codes_envois_fenetre = models.PositiveIntegerField(
        "Nombre de demandes d'envoi dans la fenêtre",
        default=0,
        editable=False,
    )

    codes_echecs_fenetre = models.PositiveIntegerField(
        "Nombre de vérifications échouées dans la fenêtre",
        default=0,
        editable=False,
    )

    codes_bloque_jusqua = models.DateTimeField(
        "Demandes de codes bloquées jusqu'au",
        null=True,
        blank=True,
        editable=False,
    )

    cree_le = models.DateTimeField(auto_now_add=True)
    modifie_le = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["nom", "pk"]
        verbose_name = "Propriétaire"
        verbose_name_plural = "Propriétaires"

        constraints = [
            models.UniqueConstraint(
                Lower("email"),
                name="credit_proprietaire_email_unique_ci",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(email__isnull=True)
                    | ~models.Q(email="")
                ),
                name="credit_proprietaire_email_non_vide",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(email_verifie_le__isnull=True)
                    | (
                        models.Q(email__isnull=False)
                        & ~models.Q(email="")
                    )
                ),
                name="credit_proprietaire_verification_avec_email",
            ),
        ]

    def __str__(self):
        return self.nom

    @property
    def email_est_verifie(self):
        """Information de vérification, pas une autorisation de connexion."""
        return bool(
            self.email
            and self.email_verifie_le is not None
        )

    def clean(self):
        super().clean()

        if self.email:
            self.email = self.email.strip().lower()
        else:
            self.email = None

        self.email_professionnel = (
            self.email_professionnel or ""
        ).strip().lower()

        self.telephone_professionnel = (
            self.telephone_professionnel or ""
        ).strip()

        self.secteur_activite = (
            self.secteur_activite or ""
        ).strip()

        self.description_activite = (
            self.description_activite or ""
        ).strip()


# ==================================================
# VÉRIFICATION PAR EMAIL
# ==================================================
class UsageCodeEmail(models.TextChoices):
    INSCRIPTION = "inscription", "Vérification à l'inscription"
    CONNEXION = "connexion", "Vérification à la connexion"


class CodeVerificationEmail(models.Model):
    """Demande de vérification ; ne conserve jamais le code en clair."""

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    proprietaire = models.ForeignKey(
        Proprietaire,
        on_delete=models.PROTECT,
        related_name="codes_verification_email",
        verbose_name="Propriétaire",
    )

    usage = models.CharField(
        "Usage du code",
        max_length=20,
        choices=UsageCodeEmail.choices,
    )

    email_destinataire = models.EmailField(
        "Adresse destinataire",
        max_length=254,
    )

    code_hache = models.CharField(
        "Empreinte du code",
        max_length=128,
        editable=False,
    )

    cree_le = models.DateTimeField(auto_now_add=True)

    expire_le = models.DateTimeField(
        "Expiration",
        default=expiration_code_email,
    )

    envoye_le = models.DateTimeField(
        "Date d'envoi",
        null=True,
        blank=True,
        editable=False,
    )

    utilise_le = models.DateTimeField(
        "Date d'utilisation",
        null=True,
        blank=True,
        editable=False,
    )

    invalide_le = models.DateTimeField(
        "Date d'invalidation",
        null=True,
        blank=True,
        editable=False,
    )

    tentatives = models.PositiveSmallIntegerField(
        "Nombre de tentatives échouées",
        default=0,
        validators=[MaxValueValidator(5)],
        editable=False,
    )

    class Meta:
        ordering = ["-cree_le"]
        verbose_name = "Code de vérification email"
        verbose_name_plural = "Codes de vérification email"

        indexes = [
            models.Index(
                fields=["proprietaire", "usage", "-cree_le"],
                name="credit_code_owner_usage_idx",
            ),
        ]

        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    usage__in=["inscription", "connexion"],
                ),
                name="credit_code_email_usage_valide",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    tentatives__gte=0,
                    tentatives__lte=5,
                ),
                name="credit_code_email_tentatives_valides",
            ),
            models.CheckConstraint(
                condition=~models.Q(code_hache=""),
                name="credit_code_email_empreinte_non_vide",
            ),
            models.CheckConstraint(
                condition=~models.Q(email_destinataire=""),
                name="credit_code_email_destinataire_non_vide",
            ),
        ]

    def __str__(self):
        return f"{self.get_usage_display()} — {self.pk}"

    @property
    def est_expire(self):
        return timezone.now() >= self.expire_le

    @property
    def est_utilisable(self):
        """
        Indique seulement l'état temporel de cette demande.

        Ne vérifie ni le code saisi, ni la session, ni l'autorisation
        du propriétaire : ces contrôles appartiennent au service.
        """
        return (
            self.envoye_le is not None
            and self.utilise_le is None
            and self.invalide_le is None
            and self.tentatives < 5
            and not self.est_expire
        )

    def clean(self):
        super().clean()

        if self.email_destinataire:
            self.email_destinataire = (
                self.email_destinataire.strip().lower()
            )


# ==================================================
# FICHES CLIENTS ET FOURNISSEURS
# ==================================================
class FicheBase(models.Model):
    """Informations communes aux clients et fournisseurs."""

    proprietaire = models.ForeignKey(
        Proprietaire,
        on_delete=models.PROTECT,
        related_name="%(app_label)s_%(class)s_fiches",
        verbose_name="Propriétaire",
    )

    nom = models.CharField(
        "Nom",
        max_length=150,
    )

    telephone = models.CharField(
        "Téléphone",
        max_length=30,
    )

    adresse = models.CharField(
        "Adresse",
        max_length=255,
        blank=True,
    )

    note_interne = models.TextField(
        "Note interne",
        blank=True,
    )

    actif = models.BooleanField(
        "Fiche active",
        default=True,
    )

    cree_le = models.DateTimeField(auto_now_add=True)
    modifie_le = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True
        ordering = ["nom", "pk"]

    def __str__(self):
        return self.nom

    @property
    def total_dettes(self):
        if self.pk is None:
            return ZERO

        return self.dettes.aggregate(
            total=Sum("montant"),
        )["total"] or ZERO


class Client(FicheBase):
    """Personne qui doit de l'argent au propriétaire."""

    class Meta(FicheBase.Meta):
        abstract = False
        verbose_name = "Client"
        verbose_name_plural = "Clients"

    @property
    def total_recu(self):
        if self.pk is None:
            return ZERO

        return Paiement.objects.filter(
            dette__client=self,
            statut=StatutPaiement.VALIDE,
        ).aggregate(
            total=Sum("montant"),
        )["total"] or ZERO

    @property
    def reste_a_recevoir(self):
        return self.total_dettes - self.total_recu


class Fournisseur(FicheBase):
    """Personne à qui le propriétaire doit de l'argent."""

    class Meta(FicheBase.Meta):
        abstract = False
        verbose_name = "Fournisseur"
        verbose_name_plural = "Fournisseurs"

    @property
    def total_verse(self):
        if self.pk is None:
            return ZERO

        return ReglementFournisseur.objects.filter(
            dette__fournisseur=self,
            statut=StatutPaiement.VALIDE,
        ).aggregate(
            total=Sum("montant"),
        )["total"] or ZERO

    @property
    def reste_a_payer(self):
        return self.total_dettes - self.total_verse


# ==================================================
# DETTES
# ==================================================
class DetteBase(models.Model):
    """Montant initial d'une dette et calcul de son solde."""

    date = models.DateField(
        "Date de la dette",
        default=timezone.localdate,
    )

    date_echeance = models.DateField(
        "Date d'échéance", null=True, blank=True, db_index=True,
    )

    montant = models.DecimalField(
        "Montant initial (FCFA)",
        max_digits=14,
        decimal_places=0,
        validators=[MinValueValidator(Decimal("1"))],
    )

    description = models.TextField(
        "Description",
        blank=True,
    )

    note_interne = models.TextField(
        "Note interne",
        blank=True,
    )

    cree_le = models.DateTimeField(auto_now_add=True)
    modifie_le = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True
        ordering = ["-date", "-pk"]

        constraints = [
            models.CheckConstraint(
                condition=models.Q(montant__gt=0),
                name="%(app_label)s_%(class)s_montant_positif",
            ),
        ]

    @property
    def total_paye(self):
        """Somme des mouvements validés uniquement."""
        if self.pk is None:
            return ZERO

        return self.mouvements.filter(
            statut=StatutPaiement.VALIDE,
        ).aggregate(
            total=Sum("montant"),
        )["total"] or ZERO

    @property
    def solde(self):
        if self.montant is None:
            return ZERO

        return self.montant - self.total_paye

    @property
    def est_soldee(self):
        return self.solde == ZERO

    @property
    def etat_echeance(self):
        if getattr(self, "comptabilisee_le", None) is not None:
            return "comptabilisee"
        solde = getattr(self, "solde_echeance", None)
        if solde is None:
            solde = self.solde
        if solde == ZERO:
            return "soldee"
        if solde < ZERO:
            return "excedent"
        if self.date_echeance is None:
            return "sans_echeance"
        aujourd_hui = timezone.localdate()
        if self.date_echeance < aujourd_hui:
            return "retard"
        if self.date_echeance == aujourd_hui:
            return "aujourdhui"
        return "a_venir"


class Dette(DetteBase):
    """Dette d'un client envers le propriétaire."""

    comptabilisee_le = models.DateTimeField(
        "Date de comptabilisation",
        null=True,
        blank=True,
        editable=False,
        db_index=True,
    )


    client = models.ForeignKey(
        Client,
        on_delete=models.PROTECT,
        related_name="dettes",
        verbose_name="Client",
    )

    class Meta(DetteBase.Meta):
        abstract = False
        verbose_name = "Dette client"
        verbose_name_plural = "Dettes clients"

    @property
    def numero(self):
        return f"DET-{self.pk:06d}" if self.pk else ""

    def __str__(self):
        return self.numero or "Nouvelle dette client"


class DetteFournisseur(DetteBase):
    """Dette du propriétaire envers un fournisseur."""

    comptabilisee_le = models.DateTimeField(
        "Date de comptabilisation",
        null=True,
        blank=True,
        editable=False,
        db_index=True,
    )

    fournisseur = models.ForeignKey(
        Fournisseur,
        on_delete=models.PROTECT,
        related_name="dettes",
        verbose_name="Fournisseur",
    )

    class Meta(DetteBase.Meta):
        abstract = False
        verbose_name = "Dette fournisseur"
        verbose_name_plural = "Dettes fournisseurs"

    @property
    def numero(self):
        return f"DF-{self.pk:06d}" if self.pk else ""

    def __str__(self):
        return self.numero or "Nouvelle dette fournisseur"


# ==================================================
# CHOIX COMMUNS AUX MOUVEMENTS D'ARGENT
# ==================================================
class ModePaiement(models.TextChoices):
    ESPECES = "especes", "Espèces"
    VIREMENT = "virement", "Virement"
    MOBILE_MONEY = "mobile_money", "Mobile money"
    CHEQUE = "cheque", "Chèque"
    AUTRE = "autre", "Autre"


class StatutPaiement(models.TextChoices):
    VALIDE = "valide", "Validé"
    ANNULE = "annule", "Annulé"


# ==================================================
# ENCAISSEMENTS ET RÈGLEMENTS
# ==================================================
class MouvementBase(models.Model):
    """Informations communes à un mouvement d'argent."""

    montant = models.DecimalField(
        "Montant (FCFA)",
        max_digits=14,
        decimal_places=0,
        validators=[MinValueValidator(Decimal("1"))],
    )

    date_paiement = models.DateField(
        "Date du paiement",
        default=timezone.localdate,
    )

    mode_paiement = models.CharField(
        "Mode de paiement",
        max_length=20,
        choices=ModePaiement.choices,
        default=ModePaiement.ESPECES,
    )

    statut = models.CharField(
        "Statut",
        max_length=10,
        choices=StatutPaiement.choices,
        default=StatutPaiement.VALIDE,
    )

    reference = models.CharField(
        "Référence externe ou provisoire",
        max_length=100,
        blank=True,
    )

    note_interne = models.TextField(
        "Note interne",
        blank=True,
    )

    motif_annulation = models.TextField(
        "Motif d'annulation",
        blank=True,
    )

    annule_le = models.DateTimeField(
        "Date d'annulation",
        null=True,
        blank=True,
    )

    cree_le = models.DateTimeField(auto_now_add=True)
    modifie_le = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True
        ordering = ["-date_paiement", "-pk"]

        constraints = [
            models.CheckConstraint(
                condition=models.Q(montant__gt=0),
                name="%(app_label)s_%(class)s_montant_positif",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    statut__in=["valide", "annule"],
                ),
                name="%(app_label)s_%(class)s_statut_valide",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    mode_paiement__in=[
                        "especes",
                        "virement",
                        "mobile_money",
                        "cheque",
                        "autre",
                    ],
                ),
                name="%(app_label)s_%(class)s_mode_valide",
            ),
        ]


class Paiement(MouvementBase):
    """Argent reçu d'un client pour une dette précise."""

    dette = models.ForeignKey(
        Dette,
        on_delete=models.PROTECT,
        related_name="mouvements",
        verbose_name="Dette client",
    )

    class Meta(MouvementBase.Meta):
        abstract = False
        verbose_name = "Encaissement client"
        verbose_name_plural = "Encaissements clients"

    @property
    def numero(self):
        return f"PAY-{self.pk:06d}" if self.pk else ""

    def __str__(self):
        return self.numero or "Nouvel encaissement"


class ReglementFournisseur(MouvementBase):
    """Argent versé par le propriétaire à un fournisseur."""

    dette = models.ForeignKey(
        DetteFournisseur,
        on_delete=models.PROTECT,
        related_name="mouvements",
        verbose_name="Fournisseur",
    )

    class Meta(MouvementBase.Meta):
        abstract = False
        verbose_name = "Règlement fournisseur"
        verbose_name_plural = "Règlements fournisseurs"

    @property
    def numero(self):
        return f"REG-{self.pk:06d}" if self.pk else ""

    def __str__(self):
        return self.numero or "Nouveau règlement"

# ==================================================
# HISTORIQUE ADMINISTRATIF DES PROPRIÉTAIRES
# ==================================================


class ActionAdministrationProprietaire(models.TextChoices):
    MODIFICATION_PROFIL = (
        "modification_profil",
        "Modification du profil",
    )

    SUSPENSION_ESPACE = (
        "suspension_espace",
        "Suspension de l'espace",
    )

    REACTIVATION_ESPACE = (
        "reactivation_espace",
        "Réactivation de l'espace",
    )


class HistoriqueAdministrationProprietaire(models.Model):
    """Trace les actions de l'administration personnalisée."""

    proprietaire = models.ForeignKey(
        Proprietaire,
        on_delete=models.PROTECT,
        related_name="historique_administration",
        verbose_name="Propriétaire",
    )

    administrateur = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="actions_administration_proprietaires",
        verbose_name="Administrateur",
    )

    action = models.CharField(
        "Action",
        max_length=30,
        choices=ActionAdministrationProprietaire.choices,
    )

    motif = models.TextField(
        "Motif",
        max_length=1000,
        blank=True,
    )

    champs_modifies = models.JSONField(
        "Noms des champs modifiés",
        default=list,
        blank=True,
    )

    cree_le = models.DateTimeField(
        "Date de l'action",
        auto_now_add=True,
    )

    class Meta:
        ordering = ["-cree_le", "-pk"]
        verbose_name = "Action administrative sur un propriétaire"
        verbose_name_plural = "Historique administratif des propriétaires"

        indexes = [
            models.Index(
                fields=["proprietaire", "-cree_le"],
                name="credit_hist_owner_date_idx",
            ),
        ]

        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    action__in=[
                        "modification_profil",
                        "suspension_espace",
                        "reactivation_espace",
                    ],
                ),
                name="credit_hist_action_valide",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(action="modification_profil")
                    | ~models.Q(motif="")
                ),
                name="credit_hist_etat_motif",
            ),
        ]

    def __str__(self):
        return (
            f"{self.get_action_display()} "
            f"— propriétaire #{self.proprietaire_id}"
        )


# ==================================================
# OFFRES D'ABONNEMENT CRÉDITPRO
# ==================================================
class TypeOffreAbonnement(models.TextChoices):
    ESSAI = "essai", "Essai gratuit"
    MENSUELLE = "mensuelle", "Mensuelle"
    ANNUELLE = "annuelle", "Annuelle"


class OffreAbonnement(models.Model):
    """Offre commerciale disponible pour les propriétaires."""

    code = models.SlugField(
        "Code de l'offre",
        max_length=50,
        unique=True,
    )

    nom = models.CharField(
        "Nom de l'offre",
        max_length=100,
    )

    type_offre = models.CharField(
        "Type d'offre",
        max_length=20,
        choices=TypeOffreAbonnement.choices,
    )

    prix = models.DecimalField(
        "Prix (FCFA)",
        max_digits=14,
        decimal_places=0,
        validators=[MinValueValidator(Decimal("0"))],
    )

    description = models.TextField(
        "Description",
        blank=True,
    )

    active = models.BooleanField(
        "Disponible pour de nouvelles attributions",
        default=True,
    )

    cree_le = models.DateTimeField(auto_now_add=True)
    modifie_le = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["prix", "nom", "pk"]
        verbose_name = "Offre d'abonnement"
        verbose_name_plural = "Offres d'abonnement"

        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    type_offre__in=[
                        "essai",
                        "mensuelle",
                        "annuelle",
                    ],
                ),
                name="credit_offre_type_valide",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(type_offre="essai", prix=0)
                    | models.Q(
                        type_offre__in=["mensuelle", "annuelle"],
                        prix__gt=0,
                    )
                ),
                name="credit_offre_prix_valide",
            ),
        ]

    def __str__(self):
        return self.nom

    def clean(self):
        super().clean()

        if self.prix is None:
            return

        if (
            self.type_offre == TypeOffreAbonnement.ESSAI
            and self.prix != Decimal("0")
        ):
            raise ValidationError({
                "prix": "L'offre d'essai doit être gratuite.",
            })

        if (
            self.type_offre in (
                TypeOffreAbonnement.MENSUELLE,
                TypeOffreAbonnement.ANNUELLE,
            )
            and self.prix <= Decimal("0")
        ):
            raise ValidationError({
                "prix": "Une offre payante doit avoir un prix positif.",
            })
# ==================================================
# PÉRIODES D'ABONNEMENT DES PROPRIÉTAIRES
# ==================================================


class Abonnement(models.Model):
    """Une période attribuée à un propriétaire.

    Chaque renouvellement crée une nouvelle période.
    Les conditions appliquées sont conservées sur cette période.
    """

    proprietaire = models.ForeignKey(
        Proprietaire,
        on_delete=models.PROTECT,
        related_name="abonnements",
        verbose_name="Propriétaire",
    )

    offre = models.ForeignKey(
        OffreAbonnement,
        on_delete=models.PROTECT,
        related_name="abonnements",
        verbose_name="Offre",
    )

    # Copie des conditions au moment de l'attribution.
    nom_offre_applique = models.CharField(
        "Nom de l'offre appliquée",
        max_length=100,
    )

    type_offre_applique = models.CharField(
        "Type d'offre appliqué",
        max_length=20,
        choices=TypeOffreAbonnement.choices,
    )

    # Colonne calculée virtuelle :
    # 1 pour un essai, NULL pour une période payante.
    # Ne pas renseigner ce champ dans les services.
    marqueur_essai = models.GeneratedField(
        verbose_name="Marqueur technique de l'essai",
        expression=models.Case(
            models.When(
                type_offre_applique="essai",
                then=models.Value(1),
            ),
            default=models.Value(None),
            output_field=models.IntegerField(),
        ),
        output_field=models.IntegerField(),
        db_persist=False,
        null=True,
        blank=True,
    )

    prix_applique = models.DecimalField(
        "Prix appliqué (FCFA)",
        max_digits=14,
        decimal_places=0,
        validators=[MinValueValidator(Decimal("0"))],
    )

    debut_le = models.DateTimeField(
        "Début de la période",
    )

    echeance_le = models.DateTimeField(
        "Échéance",
    )

    fin_grace_le = models.DateTimeField(
        "Fin de la période de grâce",
    )

    annule_le = models.DateTimeField(
        "Date d'annulation de la période",
        null=True,
        blank=True,
        editable=False,
    )

    motif_annulation = models.TextField(
        "Motif d'annulation",
        blank=True,
    )

    attribue_par = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="abonnements_attribues",
        verbose_name="Administrateur ayant attribué la période",
        null=True,
        blank=True,
    )

    cree_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-debut_le", "-pk"]
        verbose_name = "Abonnement"
        verbose_name_plural = "Abonnements"

        indexes = [
            models.Index(
                fields=["proprietaire", "-debut_le"],
                name="credit_abo_owner_debut_idx",
            ),
            models.Index(
                fields=["echeance_le"],
                name="credit_abo_echeance_idx",
            ),
        ]

        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    type_offre_applique__in=[
                        "essai",
                        "mensuelle",
                        "annuelle",
                    ],
                ),
                name="credit_abo_type_valide",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        type_offre_applique="essai",
                        prix_applique=0,
                    )
                    | models.Q(
                        type_offre_applique__in=[
                            "mensuelle",
                            "annuelle",
                        ],
                        prix_applique__gt=0,
                    )
                ),
                name="credit_abo_prix_valide",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    echeance_le__gt=models.F("debut_le"),
                ),
                name="credit_abo_dates_valides",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    fin_grace_le__gte=models.F("echeance_le"),
                ),
                name="credit_abo_grace_valide",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        annule_le__isnull=True,
                        motif_annulation="",
                    )
                    | (
                        models.Q(annule_le__isnull=False)
                        & ~models.Q(motif_annulation="")
                    )
                ),
                name="credit_abo_annulation_valide",
            ),
            models.UniqueConstraint(
                fields=["proprietaire", "marqueur_essai"],
                name="credit_abo_un_essai_owner",
            ),
        ]

    def __str__(self):
        return (
            f"{self.nom_offre_applique} "
            f"— propriétaire #{self.proprietaire_id}"
        )

    def clean(self):
        super().clean()

        erreurs = {}

        if (
            self.debut_le is not None
            and self.echeance_le is not None
            and self.echeance_le <= self.debut_le
        ):
            erreurs["echeance_le"] = (
                "L'échéance doit être postérieure au début."
            )

        if (
            self.echeance_le is not None
            and self.fin_grace_le is not None
            and self.fin_grace_le < self.echeance_le
        ):
            erreurs["fin_grace_le"] = (
                "La fin de grâce ne peut pas précéder l'échéance."
            )

        if self.annule_le is not None:
            if not self.motif_annulation.strip():
                erreurs["motif_annulation"] = (
                    "Indiquez le motif de l'annulation."
                )
        elif self.motif_annulation:
            erreurs["motif_annulation"] = (
                "Une période non annulée ne doit pas avoir "
                "de motif d'annulation."
            )

        if erreurs:
            raise ValidationError(erreurs)


# ==================================================
# PARAMÈTRES DE LA PLATEFORME
# ==================================================
class ParametresPlateforme(models.Model):
    """Configuration globale unique de CréditPro."""

    id = models.PositiveSmallIntegerField(
        primary_key=True,
        default=1,
        editable=False,
    )

    # ==================================================
    # INFORMATIONS GÉNÉRALES
    # ==================================================
    nom_plateforme = models.CharField(
        "Nom de la plateforme",
        max_length=100,
        default="CréditPro",
    )

    organisation = models.CharField(
        "Organisation",
        max_length=150,
        blank=True,
    )

    email_contact = models.EmailField(
        "E-mail de contact",
        max_length=254,
        blank=True,
    )

    couleur_principale = models.CharField(
        "Couleur principale",
        max_length=7,
        default="#10B981",
        validators=[
            RegexValidator(
                regex=r"\A#[0-9A-Fa-f]{6}\Z",
                message=(
                    "Saisissez une couleur au format hexadécimal, "
                    "par exemple #10B981."
                ),
            ),
        ],
    )

    # ==================================================
    # NOTIFICATIONS ADMINISTRATIVES — RÉGLAGES GÉNÉRAUX
    # ==================================================
    alertes_administratives_activees = models.BooleanField(
        "Recevoir les alertes administratives",
        default=False,
    )

    rappels_echeance_actives = models.BooleanField(
        "Recevoir les rappels d'échéance des abonnements",
        default=False,
    )

    email_notifications = models.EmailField(
        "Adresse destinataire des notifications",
        max_length=254,
        blank=True,
        default="",
    )

    # ==================================================
    # ÉVÉNEMENT — NOUVEAU PROPRIÉTAIRE
    # ==================================================
    notif_nouveau_proprietaire_admin = models.BooleanField(
        "Nouveau propriétaire — dans l'administration",
        default=False,
    )

    notif_nouveau_proprietaire_email = models.BooleanField(
        "Nouveau propriétaire — par e-mail",
        default=False,
    )

    # ==================================================
    # ÉVÉNEMENT — SUSPENSION OU RÉACTIVATION
    # ==================================================
    notif_etat_proprietaire_admin = models.BooleanField(
        "Suspension ou réactivation — dans l'administration",
        default=False,
    )

    notif_etat_proprietaire_email = models.BooleanField(
        "Suspension ou réactivation — par e-mail",
        default=False,
    )

    # ==================================================
    # ÉVÉNEMENT — ABONNEMENT BIENTÔT EXPIRÉ
    # ==================================================
    notif_abonnement_echeance_admin = models.BooleanField(
        "Abonnement bientôt expiré — dans l'administration",
        default=False,
    )

    notif_abonnement_echeance_email = models.BooleanField(
        "Abonnement bientôt expiré — par e-mail",
        default=False,
    )

    # ==================================================
    # ÉVÉNEMENT — PAIEMENT CONFIRMÉ
    # ==================================================
    notif_paiement_confirme_admin = models.BooleanField(
        "Paiement confirmé — dans l'administration",
        default=False,
    )

    notif_paiement_confirme_email = models.BooleanField(
        "Paiement confirmé — par e-mail",
        default=False,
    )

    # ==================================================
    # ÉVÉNEMENT — PAIEMENT ÉCHOUÉ
    # ==================================================
    notif_paiement_echoue_admin = models.BooleanField(
        "Paiement échoué — dans l'administration",
        default=False,
    )

    notif_paiement_echoue_email = models.BooleanField(
        "Paiement échoué — par e-mail",
        default=False,
    )

    # ==================================================
    # ÉVÉNEMENT — NOUVEL ADMINISTRATEUR
    # ==================================================
    notif_nouvel_administrateur_admin = models.BooleanField(
        "Nouvel administrateur — dans l'administration",
        default=False,
    )

    notif_nouvel_administrateur_email = models.BooleanField(
        "Nouvel administrateur — par e-mail",
        default=False,
    )

    # ==================================================
    # ÉVÉNEMENT — ALERTE DE SÉCURITÉ
    # ==================================================
    notif_securite_admin = models.BooleanField(
        "Alerte de sécurité — dans l'administration",
        default=False,
    )

    notif_securite_email = models.BooleanField(
        "Alerte de sécurité — par e-mail",
        default=False,
    )

    # Liste réutilisable pour la validation des choix par e-mail.
    CHAMPS_EVENEMENTS_EMAIL = (
        "notif_nouveau_proprietaire_email",
        "notif_etat_proprietaire_email",
        "notif_abonnement_echeance_email",
        "notif_paiement_confirme_email",
        "notif_paiement_echoue_email",
        "notif_nouvel_administrateur_email",
        "notif_securite_email",
    )

    # ==================================================
    # SUIVI DES MODIFICATIONS
    # ==================================================
    modifie_par = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="modifications_parametres_plateforme",
        verbose_name="Dernier administrateur ayant modifié les paramètres",
        null=True,
        blank=True,
        editable=False,
    )

    cree_le = models.DateTimeField(
        "Date de création",
        auto_now_add=True,
    )

    modifie_le = models.DateTimeField(
        "Dernière modification",
        auto_now=True,
    )

    class Meta:
        verbose_name = "Paramètres de la plateforme"
        verbose_name_plural = "Paramètres de la plateforme"

        constraints = [
            models.CheckConstraint(
                condition=models.Q(id=1),
                name="credit_parametres_id_unique",
            ),
            models.CheckConstraint(
                condition=~models.Q(nom_plateforme=""),
                name="credit_parametres_nom_non_vide",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        alertes_administratives_activees=False,
                        rappels_echeance_actives=False,
                        notif_nouveau_proprietaire_email=False,
                        notif_etat_proprietaire_email=False,
                        notif_abonnement_echeance_email=False,
                        notif_paiement_confirme_email=False,
                        notif_paiement_echoue_email=False,
                        notif_nouvel_administrateur_email=False,
                        notif_securite_email=False,
                    )
                    | ~models.Q(email_notifications="")
                ),
                name="credit_param_notif_email_requis",
            ),
        ]

    def __str__(self):
        return f"Paramètres — {self.nom_plateforme}"

    @property
    def adresse_notifications_requise(self):
        """Indique si la configuration exige une adresse destinataire."""
        return (
            self.alertes_administratives_activees
            or self.rappels_echeance_actives
            or any(
                getattr(self, champ)
                for champ in self.CHAMPS_EVENEMENTS_EMAIL
            )
        )

    def clean(self):
        super().clean()

        self.nom_plateforme = (
            self.nom_plateforme or ""
        ).strip()

        self.organisation = (
            self.organisation or ""
        ).strip()

        self.email_contact = (
            self.email_contact or ""
        ).strip().lower()

        self.couleur_principale = (
            self.couleur_principale or ""
        ).strip().upper()

        self.email_notifications = (
            self.email_notifications or ""
        ).strip().lower()

        erreurs = {}

        if self.pk != 1:
            erreurs["id"] = (
                "La configuration de la plateforme doit avoir "
                "l'identifiant 1."
            )

        if not self.nom_plateforme:
            erreurs["nom_plateforme"] = (
                "Le nom de la plateforme est obligatoire."
            )

        if (
            self.adresse_notifications_requise
            and not self.email_notifications
        ):
            # Erreur globale compatible avec le formulaire Général.
            erreurs["__all__"] = (
                "Indiquez une adresse destinataire lorsqu'une "
                "préférence générale de notification ou un événement "
                "par e-mail est activé."
            )

        if erreurs:
            raise ValidationError(erreurs)


# ==================================================
# RÈGLES D'EXPIRATION DES ABONNEMENTS
# ==================================================
class RegleExpirationAbonnement(models.TextChoices):
    LECTURE_SEULE = (
        "lecture_seule",
        "Lecture et export uniquement dès l'échéance",
    )

    DELAI_GRACE = (
        "delai_grace",
        "Délai de grâce, puis lecture et export uniquement",
    )


# ==================================================
# PARAMÈTRES GLOBAUX DES ABONNEMENTS
# ==================================================
class ParametresAbonnement(models.Model):
    """Configuration unique des règles d'abonnement de CréditPro."""

    id = models.PositiveSmallIntegerField(
        primary_key=True,
        default=1,
        editable=False,
    )

    # ==================================================
    # PÉRIODE D'ESSAI
    # ==================================================
    essai_active = models.BooleanField(
        "Activer la période d'essai",
        default=True,
    )

    duree_essai_jours = models.PositiveSmallIntegerField(
        "Durée de l'essai en jours",
        default=30,
        validators=[
            MinValueValidator(1),
            MaxValueValidator(365),
        ],
    )

    # ==================================================
    # EXPIRATION ET GRÂCE
    # ==================================================
    regle_expiration = models.CharField(
        "Règle à l'expiration",
        max_length=20,
        choices=RegleExpirationAbonnement.choices,
        default=RegleExpirationAbonnement.DELAI_GRACE,
    )

    duree_grace_jours = models.PositiveSmallIntegerField(
        "Durée du délai de grâce en jours",
        default=3,
        validators=[
            MinValueValidator(1),
            MaxValueValidator(30),
        ],
    )

    seuil_expiration_jours = models.PositiveSmallIntegerField(
        "Seuil d'échéance proche en jours",
        default=7,
        validators=[
            MinValueValidator(1),
            MaxValueValidator(30),
        ],
    )

    # ==================================================
    # RENOUVELLEMENT
    # ==================================================
    renouvellement_anticipe_autorise = models.BooleanField(
        "Autoriser le renouvellement avant échéance",
        default=True,
    )

    # Le renouvellement automatique n'est pas activable ici.
    # Il sera traité après vérification des possibilités
    # de paiement récurrent et du consentement du propriétaire.

    # ==================================================
    # SUIVI DES MODIFICATIONS
    # ==================================================
    modifie_par = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="modifications_parametres_abonnement",
        verbose_name="Dernier administrateur ayant modifié les règles",
        null=True,
        blank=True,
        editable=False,
    )

    cree_le = models.DateTimeField(
        "Date de création",
        auto_now_add=True,
    )

    modifie_le = models.DateTimeField(
        "Dernière modification",
        auto_now=True,
    )

    class Meta:
        verbose_name = "Paramètres des abonnements"
        verbose_name_plural = "Paramètres des abonnements"

        constraints = [
            models.CheckConstraint(
                condition=models.Q(id=1),
                name="credit_param_abo_id_unique",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    duree_essai_jours__gte=1,
                    duree_essai_jours__lte=365,
                ),
                name="credit_param_abo_essai_valide",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    regle_expiration__in=[
                        "lecture_seule",
                        "delai_grace",
                    ],
                ),
                name="credit_param_abo_expiration",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    duree_grace_jours__gte=1,
                    duree_grace_jours__lte=30,
                ),
                name="credit_param_abo_grace_valide",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    seuil_expiration_jours__gte=1,
                    seuil_expiration_jours__lte=30,
                ),
                name="credit_param_abo_seuil_valide",
            ),
        ]

    def __str__(self):
        return "Configuration des abonnements CréditPro"

    @property
    def duree_grace_effective_jours(self):
        """Durée à appliquer aux nouvelles périodes."""
        if (
            self.regle_expiration
            == RegleExpirationAbonnement.DELAI_GRACE
        ):
            return self.duree_grace_jours

        return 0

    def clean(self):
        super().clean()

        if self.pk != 1:
            raise ValidationError(
                "La configuration des abonnements doit avoir "
                "l'identifiant 1."
            )


# ==================================================
# TRANSACTIONS DES ABONNEMENTS
# ==================================================
class StatutTransactionAbonnement(models.TextChoices):
    PREPAREE = "preparee", "Préparée"
    CREATION_EN_COURS = (
        "creation_en_cours",
        "Création du paiement en cours",
    )
    EN_ATTENTE = "en_attente", "En attente de paiement"
    PAYEE = "payee", "Payée"
    ECHOUEE = "echouee", "Échouée"
    ANNULEE = "annulee", "Annulée"


class EnvironnementPaiementAbonnement(models.TextChoices):
    TEST = "test", "Test"
    PRODUCTION = "production", "Production"


class MoyenPaiementAbonnement(models.TextChoices):
    WAVE = "wave", "Wave"
    ORANGE_MONEY = "orange_money", "Orange Money"


class PrestatairePaiementAbonnement(models.TextChoices):
    PAYDUNYA = "paydunya", "PayDunya — historique"
    PAYTECH = "paytech", "PayTech"


class TransactionAbonnement(models.Model):
    """Tentative de paiement pour une offre d'abonnement.

    Les conditions commerciales sont copiées à la préparation.

    Le statut de paiement et l'attribution de la période sont
    distincts. Une transaction payée peut nécessiter une
    intervention avant l'attribution de sa période.

    Les changements de statut doivent passer par les services
    de paiement, pas par les données reçues du navigateur.
    """

    prestataire = models.CharField(
        "Prestataire de paiement",
        max_length=20,
        choices=PrestatairePaiementAbonnement.choices,
        default=PrestatairePaiementAbonnement.PAYDUNYA,
        editable=False,
    )

    commande = models.ForeignKey(
        "CommandeAbonnement", on_delete=models.PROTECT,
        related_name="tentatives", null=True, blank=True, editable=False,
        verbose_name="Commande d'abonnement",
    )

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    proprietaire = models.ForeignKey(
        Proprietaire,
        on_delete=models.PROTECT,
        related_name="transactions_abonnement",
        verbose_name="Propriétaire",
    )

    offre = models.ForeignKey(
        OffreAbonnement,
        on_delete=models.PROTECT,
        related_name="transactions_abonnement",
        verbose_name="Offre choisie",
    )

    nom_offre_applique = models.CharField(
        "Nom de l'offre au paiement",
        max_length=100,
    )

    type_offre_applique = models.CharField(
        "Type de l'offre au paiement",
        max_length=20,
        choices=TypeOffreAbonnement.choices,
    )

    montant = models.DecimalField(
        "Montant attendu (FCFA)",
        max_digits=14,
        decimal_places=0,
        validators=[MinValueValidator(Decimal("1"))],
    )

    devise = models.CharField(
        "Devise",
        max_length=3,
        default="XOF",
        editable=False,
    )

    environnement = models.CharField(
        "Environnement de paiement",
        max_length=20,
        choices=EnvironnementPaiementAbonnement.choices,
        default=EnvironnementPaiementAbonnement.TEST,
        editable=False,
    )

    moyen_paiement = models.CharField(
        "Moyen de paiement choisi",
        max_length=20,
        choices=MoyenPaiementAbonnement.choices,
        blank=True,
        default="",
    )

    statut = models.CharField(
        "Statut du paiement",
        max_length=20,
        choices=StatutTransactionAbonnement.choices,
        default=StatutTransactionAbonnement.PREPAREE,
        editable=False,
    )

    reference_prestataire = models.CharField(
        "Référence du paiement chez le prestataire",
        max_length=255,
        null=True,
        blank=True,
        editable=False,
    )

    paiement_confirme_le = models.DateTimeField(
        "Date de confirmation du paiement",
        null=True,
        blank=True,
        editable=False,
    )

    abonnement = models.OneToOneField(
        Abonnement,
        on_delete=models.PROTECT,
        related_name="transaction_paiement",
        verbose_name="Période attribuée",
        null=True,
        blank=True,
        editable=False,
    )

    attribution_effectuee_le = models.DateTimeField(
        "Date d'attribution de la période",
        null=True,
        blank=True,
        editable=False,
    )

    a_verifier = models.BooleanField(
        "Nécessite une vérification",
        default=False,
        editable=False,
    )

    motif_verification = models.TextField(
        "Motif de la vérification",
        blank=True,
        editable=False,
    )

    # Suivi PayDunya : valeurs renseignees par les services serveur.
    url_paiement = models.URLField(
        "Lien de paiement PayDunya", max_length=2048,
        blank=True, default="", editable=False,
    )
    url_recu = models.URLField(
        "Lien du justificatif PayDunya", max_length=2048,
        blank=True, default="", editable=False,
    )
    facture_creee_le = models.DateTimeField(
        "Creation confirmee de la facture", null=True,
        blank=True, editable=False,
    )
    creation_resultat_incertain = models.BooleanField(
        "Resultat de creation incertain", default=False, editable=False,
    )
    derniere_verification_le = models.DateTimeField(
        "Derniere tentative de verification", null=True,
        blank=True, editable=False,
    )
    derniere_verification_reussie_le = models.DateTimeField(
        "Derniere verification reussie", null=True,
        blank=True, editable=False,
    )
    statut_prestataire = models.CharField(
        "Dernier statut verifie chez PayDunya", max_length=20,
        choices=[
            ("pending", "En attente"),
            ("completed", "Termine"),
            ("cancelled", "Annule"),
            ("failed", "Echoue"),
        ],
        blank=True, default="", editable=False,
    )
    dernier_code_prestataire = models.CharField(
        "Dernier code de reponse filtre", max_length=5,
        blank=True, default="", editable=False,
    )
    montant_verifie = models.DecimalField(
        "Montant retourne lors de la verification (FCFA)",
        max_digits=14, decimal_places=0,
        validators=[MinValueValidator(Decimal("0"))],
        null=True, blank=True, editable=False,
    )
    dernier_ipn_valide_le = models.DateTimeField(
        "Dernier IPN dont le hash a ete valide", null=True,
        blank=True, editable=False,
    )
    email_facturation = models.EmailField(
        "Adresse de facturation utilisee", max_length=254,
        blank=True, default="", editable=False,
    )

    cree_le = models.DateTimeField(auto_now_add=True)
    modifie_le = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-cree_le", "-pk"]
        verbose_name = "Transaction d'abonnement"
        verbose_name_plural = "Transactions d'abonnement"

        indexes = [
            models.Index(
                fields=["proprietaire", "-cree_le"],
                name="credit_txabo_owner_date_idx",
            ),
            models.Index(
                fields=["statut", "a_verifier"],
                name="credit_txabo_statut_idx",
            ),
        ]

        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    prestataire__in=["paydunya", "paytech"],
                ),
                name="credit_txabo_prestataire_valide",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    type_offre_applique__in=[
                        "mensuelle",
                        "annuelle",
                    ],
                ),
                name="credit_txabo_type_valide",
            ),
            models.CheckConstraint(
                condition=models.Q(montant__gt=0),
                name="credit_txabo_montant_positif",
            ),
            models.CheckConstraint(
                condition=models.Q(devise="XOF"),
                name="credit_txabo_devise_valide",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    environnement__in=["test", "production"],
                ),
                name="credit_txabo_env_valide",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    statut__in=[
                        "preparee",
                        "en_attente",
                        "creation_en_cours",
                        "payee",
                        "echouee",
                        "annulee",
                    ],
                ),
                name="credit_txabo_statut_valide",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        statut="payee",
                        paiement_confirme_le__isnull=False,
                    )
                    | (
                        ~models.Q(statut="payee")
                        & models.Q(
                            paiement_confirme_le__isnull=True,
                        )
                    )
                ),
                name="credit_txabo_confirmation",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        abonnement__isnull=True,
                        attribution_effectuee_le__isnull=True,
                    )
                    | models.Q(
                        abonnement__isnull=False,
                        attribution_effectuee_le__isnull=False,
                        statut="payee",
                    )
                ),
                name="credit_txabo_attribution",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        reference_prestataire__isnull=True,
                    )
                    | ~models.Q(reference_prestataire="")
                ),
                name="credit_txabo_reference",
            ),
            models.UniqueConstraint(
                fields=[
                    "prestataire",
                    "environnement",
                    "reference_prestataire",
                ],
                name="credit_txabo_ref_unique",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    moyen_paiement__in=[
                        "",
                        "wave",
                        "orange_money",
                    ],
                ),
                name="credit_txabo_moyen_valide",
            ),
        ]

    def __str__(self):
        return (
            f"{self.nom_offre_applique} "
            f"— {self.get_statut_display()} "
            f"— {self.pk}"
        )

    def clean(self):
        super().clean()

        erreurs = {}

        self.reference_prestataire = (
            self.reference_prestataire or ""
        ).strip() or None

        if self.abonnement_id:
            periode = self.abonnement

            if periode.proprietaire_id != self.proprietaire_id:
                erreurs["abonnement"] = (
                    "La période doit appartenir au même propriétaire."
                )
            elif (
                periode.offre_id != self.offre_id
                or periode.nom_offre_applique
                != self.nom_offre_applique
                or periode.type_offre_applique
                != self.type_offre_applique
                or periode.prix_applique != self.montant
            ):
                erreurs["abonnement"] = (
                    "Les conditions de la période doivent correspondre "
                    "à celles de la transaction."
                )

        if self.a_verifier and not (
            self.motif_verification or ""
        ).strip():
            erreurs["motif_verification"] = (
                "Indiquez le motif de la vérification."
            )

        if erreurs:
            raise ValidationError(erreurs)


# ==================================================
# EVENEMENTS IPN VALIDES — ABONNEMENTS
# ==================================================
class EvenementIPNAbonnement(models.Model):
    """Journal minimal des IPN reconnus et dont le hash est valide.

    Ne pas y stocker le corps brut, les cles API ou le hash recu.
    Plusieurs receptions du meme evenement sont permises.
    La deduplication des effets metier appartient au service.
    Un hash valide ne suffit pas a confirmer un paiement.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    transaction = models.ForeignKey(
        TransactionAbonnement, on_delete=models.PROTECT,
        related_name="evenements_ipn", verbose_name="Transaction d'abonnement",
    )
    statut_annonce = models.CharField(
        "Statut annonce, non encore confirme", max_length=20,
        choices=[
            ("pending", "En attente"), ("completed", "Termine"),
            ("cancelled", "Annule"), ("failed", "Echoue"),
        ],
        editable=False,
    )
    recu_le = models.DateTimeField(auto_now_add=True)
    traite_le = models.DateTimeField(null=True, blank=True, editable=False)
    resultat = models.CharField(
        max_length=20,
        choices=[
            ("a_traiter", "A traiter"),
            ("traite", "Traite"),
            ("sans_effet", "Deja applique ou sans effet"),
            ("a_verifier", "A verifier"),
        ],
        default="a_traiter", editable=False,
    )
    code_diagnostic = models.CharField(
        "Code interne sans donnees sensibles", max_length=50,
        blank=True, default="", editable=False,
    )

    class Meta:
        ordering = ["-recu_le", "-pk"]
        verbose_name = "Evenement IPN d'abonnement"
        verbose_name_plural = "Evenements IPN d'abonnement"
        indexes = [
            models.Index(fields=["transaction", "-recu_le"],
                         name="credit_ipn_tx_date_idx"),
            models.Index(fields=["resultat", "recu_le"],
                         name="credit_ipn_resultat_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(statut_annonce__in=[
                    "pending", "completed", "cancelled", "failed",
                ]), name="credit_ipn_statut_valide",
            ),
            models.CheckConstraint(
                condition=models.Q(resultat__in=[
                    "a_traiter", "traite", "sans_effet", "a_verifier",
                ]), name="credit_ipn_resultat_valide",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(resultat="a_traiter", traite_le__isnull=True)
                    | models.Q(
                        resultat__in=["traite", "sans_effet", "a_verifier"],
                        traite_le__isnull=False,
                    )
                ), name="credit_ipn_traitement_date",
            ),
        ]

    def __str__(self):
        return f"IPN {self.transaction_id} — {self.resultat}"


# ==================================================
# NOTIFICATIONS DU PROPRIETAIRE — ABONNEMENTS
# ==================================================
class TypeNotificationAbonnement(models.TextChoices):
    PAIEMENT_CONFIRME = "paiement_confirme", "Paiement confirme"
    ABONNEMENT_ATTRIBUE = "abonnement_attribue", "Abonnement attribue"
    PAIEMENT_ECHOUE = "paiement_echoue", "Paiement echoue"
    PAIEMENT_ANNULE = "paiement_annule", "Paiement annule"
    VERIFICATION_REQUISE = "verification_requise", "Verification requise"
    RECU_DISPONIBLE = "recu_disponible", "Justificatif disponible"


class NotificationAbonnement(models.Model):
    """Une notification par type et transaction.

    Le destinataire est transaction.proprietaire : pas de copie
    du proprietaire pouvant diverger de celui de la transaction.
    Les vues doivent filtrer par le proprietaire connecte.
    La presence d'un recu ne prouve pas la livraison d'un email.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    transaction = models.ForeignKey(
        TransactionAbonnement, on_delete=models.PROTECT,
        related_name="notifications_proprietaire",
        verbose_name="Transaction d'abonnement",
    )
    type_notification = models.CharField(
        max_length=30, choices=TypeNotificationAbonnement.choices,
        editable=False,
    )
    cree_le = models.DateTimeField(auto_now_add=True)
    lue_le = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        ordering = ["-cree_le", "-pk"]
        verbose_name = "Notification d'abonnement"
        verbose_name_plural = "Notifications d'abonnement"
        indexes = [
            models.Index(fields=["transaction", "-cree_le"],
                         name="credit_notif_tx_date_idx"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["transaction", "type_notification"],
                name="credit_notif_tx_type_unique",
            ),
            models.CheckConstraint(
                condition=models.Q(type_notification__in=[
                    "paiement_confirme", "abonnement_attribue",
                    "paiement_echoue", "paiement_annule",
                    "verification_requise", "recu_disponible",
                ]), name="credit_notif_type_valide",
            ),
        ]

    @property
    def est_lue(self):
        return self.lue_le is not None

    def __str__(self):
        return f"{self.get_type_notification_display()} — {self.transaction_id}"


class CommandeAbonnement(models.Model):
    """Achat logique regroupant les tentatives de paiement.

    L'existence de la commande ne prouve aucun encaissement.
    Seul le service d'attribution doit renseigner abonnement.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    proprietaire = models.ForeignKey(
        Proprietaire, on_delete=models.PROTECT,
        related_name="commandes_abonnement", verbose_name="Propriétaire",
    )
    offre = models.ForeignKey(
        OffreAbonnement, on_delete=models.PROTECT,
        related_name="commandes_abonnement", verbose_name="Offre choisie",
    )
    nom_offre_applique = models.CharField(max_length=100)
    type_offre_applique = models.CharField(
        max_length=20, choices=TypeOffreAbonnement.choices,
    )
    montant = models.DecimalField(
        max_digits=14, decimal_places=0,
        validators=[MinValueValidator(Decimal("1"))],
    )
    devise = models.CharField(max_length=3, default="XOF", editable=False)
    environnement = models.CharField(
        max_length=20, choices=EnvironnementPaiementAbonnement.choices,
        editable=False,
    )
    abonnement = models.OneToOneField(
        Abonnement, on_delete=models.PROTECT,
        related_name="commande_paiement", null=True, blank=True,
        editable=False,
    )
    cree_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-cree_le", "-pk"]
        verbose_name = "Commande d'abonnement"
        verbose_name_plural = "Commandes d'abonnement"
        indexes = [
            models.Index(
                fields=["proprietaire", "environnement", "-cree_le"],
                name="credit_cmd_owner_env_date_idx",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(montant__gt=0),
                name="credit_cmd_montant_positif",
            ),
            models.CheckConstraint(
                condition=models.Q(devise="XOF"),
                name="credit_cmd_devise_valide",
            ),
            models.CheckConstraint(
                condition=models.Q(environnement__in=["test", "production"]),
                name="credit_cmd_env_valide",
            ),
            models.CheckConstraint(
                condition=models.Q(type_offre_applique__in=[
                                   "mensuelle", "annuelle"]),
                name="credit_cmd_type_valide",
            ),
        ]

    def __str__(self):
        return f"{self.nom_offre_applique} - {self.pk}"

    def clean(self):
        super().clean()
        if self.abonnement_id:
            periode = self.abonnement
            if (
                periode.proprietaire_id != self.proprietaire_id
                or periode.offre_id != self.offre_id
                or periode.nom_offre_applique != self.nom_offre_applique
                or periode.type_offre_applique != self.type_offre_applique
                or periode.prix_applique != self.montant
            ):
                raise ValidationError({
                    "abonnement": "La période ne correspond pas à cette commande."
                })

from .facturation_models import DossierFacturationAbonnement

from .planification_models import AffectationPrevision, PrevisionVersement
