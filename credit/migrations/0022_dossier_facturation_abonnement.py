import uuid
from decimal import Decimal

import django.core.validators
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("credit", "0021_prestataire_paiement_abonnement")]
    operations = [migrations.CreateModel(
        name="DossierFacturationAbonnement",
        fields=[
            ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
            ("etat", models.CharField(choices=[("a_completer", "À compléter")], default="a_completer", editable=False, max_length=20)),
            ("nom_destinataire", models.CharField(editable=False, max_length=150)),
            ("email_destinataire", models.EmailField(editable=False, max_length=254)),
            ("nom_offre", models.CharField(editable=False, max_length=100)),
            ("montant_commande", models.DecimalField(decimal_places=0, editable=False, max_digits=14, validators=[django.core.validators.MinValueValidator(Decimal("1"))])),
            ("devise", models.CharField(default="XOF", editable=False, max_length=3)),
            ("debut_periode", models.DateTimeField(editable=False)),
            ("fin_periode", models.DateTimeField(editable=False)),
            ("emetteur", models.JSONField(blank=True, default=dict, editable=False)),
            ("cree_le", models.DateTimeField(auto_now_add=True)),
            ("commande", models.OneToOneField(editable=False, on_delete=django.db.models.deletion.PROTECT, related_name="dossier_facturation", to="credit.commandeabonnement")),
            ("transaction", models.OneToOneField(editable=False, on_delete=django.db.models.deletion.PROTECT, related_name="dossier_facturation", to="credit.transactionabonnement")),
            ("proprietaire", models.ForeignKey(editable=False, on_delete=django.db.models.deletion.PROTECT, related_name="dossiers_facturation", to="credit.proprietaire")),
        ],
        options={
            "ordering": ["-cree_le", "pk"],
            "verbose_name": "Dossier de facturation d'abonnement",
            "verbose_name_plural": "Dossiers de facturation d'abonnement",
            "constraints": [
                models.CheckConstraint(condition=models.Q(etat="a_completer"), name="credit_dossier_fact_brouillon"),
                models.CheckConstraint(condition=models.Q(montant_commande__gt=0), name="credit_dossier_fact_montant"),
                models.CheckConstraint(condition=models.Q(devise="XOF"), name="credit_dossier_fact_devise"),
                models.CheckConstraint(condition=models.Q(fin_periode__gt=models.F("debut_periode")), name="credit_dossier_fact_dates"),
            ],
        },
    )]
