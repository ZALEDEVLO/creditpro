import uuid
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MaxLengthValidator, MinValueValidator
from django.db import models
from django.db.models import Q, Sum
from django.utils import timezone

from .models import ModePaiement, StatutPaiement

ZERO = Decimal("0")


class PrevisionVersement(models.Model):
    dette_client = models.ForeignKey("credit.Dette", null=True, blank=True, on_delete=models.PROTECT, related_name="previsions_versements")
    dette_fournisseur = models.ForeignKey("credit.DetteFournisseur", null=True, blank=True, on_delete=models.PROTECT, related_name="previsions_versements")
    montant_prevu = models.DecimalField("Montant prévu (FCFA)", max_digits=14, decimal_places=0, validators=[MinValueValidator(Decimal("1"))])
    date_prevue = models.DateField("Date prévue", db_index=True)
    mode_envisage = models.CharField("Mode envisagé", max_length=20, choices=ModePaiement.choices, blank=True, default="")
    note = models.TextField("Note", max_length=2000, blank=True, validators=[MaxLengthValidator(2000)])
    cle_creation = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    annule_le = models.DateTimeField(null=True, blank=True, editable=False)
    motif_annulation = models.CharField(max_length=2000, blank=True, default="", editable=False)
    historique = models.JSONField(default=list, blank=True, editable=False)
    cree_le = models.DateTimeField(auto_now_add=True)
    modifie_le = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["date_prevue", "pk"]
        constraints = [
            models.CheckConstraint(condition=(Q(dette_client__isnull=False, dette_fournisseur__isnull=True) | Q(dette_client__isnull=True, dette_fournisseur__isnull=False)), name="cp_prev_dette_unique"),
            models.CheckConstraint(condition=Q(montant_prevu__gt=0), name="cp_prev_montant_positif"),
            models.CheckConstraint(condition=Q(mode_envisage__in=["", "especes", "virement", "mobile_money", "cheque", "autre"]), name="cp_prev_mode_valide"),
            models.CheckConstraint(condition=(Q(annule_le__isnull=True, motif_annulation="") | (Q(annule_le__isnull=False) & ~Q(motif_annulation=""))), name="cp_prev_annulation_valide"),
        ]

    @property
    def circuit(self):
        return "client" if self.dette_client_id else "fournisseur"

    @property
    def dette(self):
        return self.dette_client if self.dette_client_id else self.dette_fournisseur

    @property
    def numero(self):
        return f"PREV-{self.pk:06d}" if self.pk else ""

    @property
    def montant_realise(self):
        if hasattr(self, "realise_calcule"):
            return self.realise_calcule
        if not self.pk:
            return ZERO
        total = self.affectations.aggregate(
            clients=Sum("paiement__montant", filter=Q(paiement__statut=StatutPaiement.VALIDE), default=ZERO),
            fournisseurs=Sum("reglement__montant", filter=Q(reglement__statut=StatutPaiement.VALIDE), default=ZERO),
        )
        return total["clients"] + total["fournisseurs"]

    @property
    def reste_prevu(self):
        return max(ZERO, self.montant_prevu - self.montant_realise)

    def __str__(self):
        return self.numero or "Nouvelle prévision"


class AffectationPrevision(models.Model):
    prevision = models.ForeignKey(PrevisionVersement, on_delete=models.PROTECT, related_name="affectations")
    paiement = models.OneToOneField("credit.Paiement", null=True, blank=True, on_delete=models.PROTECT, related_name="affectation_prevision")
    reglement = models.OneToOneField("credit.ReglementFournisseur", null=True, blank=True, on_delete=models.PROTECT, related_name="affectation_prevision")
    cle_validation = models.UUIDField(unique=True, editable=False)
    cree_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=(Q(paiement__isnull=False, reglement__isnull=True) | Q(paiement__isnull=True, reglement__isnull=False)), name="cp_aff_mouvement_unique")]

    def clean(self):
        super().clean()
        if not self.prevision_id:
            return
        prevision = PrevisionVersement.objects.filter(pk=self.prevision_id).first()
        if prevision is None:
            return
        from .models import Paiement, ReglementFournisseur
        if self.paiement_id:
            m = Paiement.objects.filter(pk=self.paiement_id).first()
            if m and (not prevision.dette_client_id or m.dette_id != prevision.dette_client_id):
                raise ValidationError("L’encaissement et la prévision doivent concerner la même dette client.")
        if self.reglement_id:
            m = ReglementFournisseur.objects.filter(pk=self.reglement_id).first()
            if m and (not prevision.dette_fournisseur_id or m.dette_id != prevision.dette_fournisseur_id):
                raise ValidationError("Le règlement et la prévision doivent concerner la même dette fournisseur.")
