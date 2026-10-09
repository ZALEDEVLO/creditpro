from datetime import timedelta
from decimal import Decimal
import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Sum
from django.db.models.functions import Lower
from django.utils import timezone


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
    actif = models.BooleanField(
        "Espace actif",
        default=True,
    )

    # État persistant des limites d'envoi et de vérification.
    # Les services appliqueront et mettront à jour ces limites.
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
                condition=models.Q(email__isnull=False),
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
        return bool(self.email and self.email_verifie_le is not None)

    def clean(self):
        super().clean()

        if self.email:
            self.email = self.email.strip().lower()
        else:
            self.email = None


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

    # Adresse destinataire au moment de la demande.
    # Le service vérifiera qu'elle correspond encore à celle du profil.
    email_destinataire = models.EmailField(
        "Adresse destinataire",
        max_length=254,
    )

    # Contient une empreinte produite par le service,
    # jamais les six chiffres envoyés au propriétaire.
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


class Dette(DetteBase):
    """Dette d'un client envers le propriétaire."""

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