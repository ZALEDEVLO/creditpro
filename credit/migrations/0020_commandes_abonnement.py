from decimal import Decimal
import uuid
import django.core.validators
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("credit", "0019_paydunya_abonnement_ipn_notifications"),
    ]

    operations = [
        migrations.CreateModel(
            name="CommandeAbonnement",
            fields=[
                ("id", models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
                ("nom_offre_applique", models.CharField(max_length=100)),
                ("type_offre_applique", models.CharField(max_length=20, choices=[("essai", "Essai gratuit"), ("mensuelle", "Mensuelle"), ("annuelle", "Annuelle")])),
                ("montant", models.DecimalField(max_digits=14, decimal_places=0, validators=[django.core.validators.MinValueValidator(Decimal("1"))])),
                ("devise", models.CharField(max_length=3, default="XOF", editable=False)),
                ("environnement", models.CharField(max_length=20, choices=[("test", "Test"), ("production", "Production")], editable=False)),
                ("cree_le", models.DateTimeField(auto_now_add=True)),
                ("proprietaire", models.ForeignKey(to="credit.proprietaire", on_delete=django.db.models.deletion.PROTECT, related_name="commandes_abonnement", verbose_name="Propriétaire")),
                ("offre", models.ForeignKey(to="credit.offreabonnement", on_delete=django.db.models.deletion.PROTECT, related_name="commandes_abonnement", verbose_name="Offre choisie")),
                ("abonnement", models.OneToOneField(to="credit.abonnement", on_delete=django.db.models.deletion.PROTECT, related_name="commande_paiement", null=True, blank=True, editable=False)),
            ],
            options={
                "ordering": ["-cree_le", "-pk"],
                "verbose_name": "Commande d'abonnement",
                "verbose_name_plural": "Commandes d'abonnement",
                "indexes": [models.Index(fields=["proprietaire", "environnement", "-cree_le"], name="credit_cmd_owner_env_date_idx")],
                "constraints": [
                    models.CheckConstraint(condition=models.Q(montant__gt=0), name="credit_cmd_montant_positif"),
                    models.CheckConstraint(condition=models.Q(devise="XOF"), name="credit_cmd_devise_valide"),
                    models.CheckConstraint(condition=models.Q(environnement__in=["test", "production"]), name="credit_cmd_env_valide"),
                    models.CheckConstraint(condition=models.Q(type_offre_applique__in=["mensuelle", "annuelle"]), name="credit_cmd_type_valide"),
                ],
            },
        ),
        migrations.AddField(
            model_name="transactionabonnement",
            name="commande",
            field=models.ForeignKey(
                to="credit.commandeabonnement", on_delete=django.db.models.deletion.PROTECT,
                related_name="tentatives", null=True, blank=True, editable=False,
                verbose_name="Commande d'abonnement",
            ),
        ),
    ]
