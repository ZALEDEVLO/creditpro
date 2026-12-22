"""Dossier technique de facturation : ni facture emise, ni preuve d'envoi."""
from decimal import Decimal
import uuid

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models


class DossierFacturationAbonnement(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    commande = models.OneToOneField("credit.CommandeAbonnement", on_delete=models.PROTECT, related_name="dossier_facturation", editable=False)
    transaction = models.OneToOneField("credit.TransactionAbonnement", on_delete=models.PROTECT, related_name="dossier_facturation", editable=False)
    proprietaire = models.ForeignKey("credit.Proprietaire", on_delete=models.PROTECT, related_name="dossiers_facturation", editable=False)
    etat = models.CharField(max_length=20, choices=[("a_completer", "À compléter")], default="a_completer", editable=False)
    nom_destinataire = models.CharField(max_length=150, editable=False)
    email_destinataire = models.EmailField(max_length=254, editable=False)
    nom_offre = models.CharField(max_length=100, editable=False)
    montant_commande = models.DecimalField(max_digits=14, decimal_places=0, validators=[MinValueValidator(Decimal("1"))], editable=False)
    devise = models.CharField(max_length=3, default="XOF", editable=False)
    debut_periode = models.DateTimeField(editable=False)
    fin_periode = models.DateTimeField(editable=False)
    emetteur = models.JSONField(default=dict, blank=True, editable=False)
    cree_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-cree_le", "pk"]
        verbose_name = "Dossier de facturation d'abonnement"
        verbose_name_plural = "Dossiers de facturation d'abonnement"
        constraints = [
            models.CheckConstraint(condition=models.Q(etat="a_completer"), name="credit_dossier_fact_brouillon"),
            models.CheckConstraint(condition=models.Q(montant_commande__gt=0), name="credit_dossier_fact_montant"),
            models.CheckConstraint(condition=models.Q(devise="XOF"), name="credit_dossier_fact_devise"),
            models.CheckConstraint(condition=models.Q(fin_periode__gt=models.F("debut_periode")), name="credit_dossier_fact_dates"),
        ]

    def __str__(self):
        return "Dossier à compléter " + str(self.pk)

    def clean(self):
        super().clean()
        if self.transaction_id and self.commande_id:
            paiement = self.transaction
            commande = self.commande
            if (
                paiement.commande_id != commande.pk
                or paiement.proprietaire_id != self.proprietaire_id
                or commande.proprietaire_id != self.proprietaire_id
                or paiement.prestataire != "paytech" or paiement.environnement != "production"
                or commande.environnement != "production"
                or self.montant_commande != paiement.montant
                or self.montant_commande != commande.montant or self.devise != paiement.devise
            ):
                raise ValidationError("Rattachement du dossier incoherent.", code="dossier_incoherent")
        if self.emetteur != {}:
            raise ValidationError("Les informations d'emission ne sont pas prises en charge dans ce lot.", code="emission_non_disponible")
