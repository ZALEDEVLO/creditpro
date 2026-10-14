from datetime import timedelta
from decimal import Decimal

from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.utils import timezone


class MigrationUniciteEssaiTests(TransactionTestCase):
    """Vérifie la migration avec des abonnements déjà enregistrés."""

    migrate_from = [
        ("credit", "0014_proprietaire_telephone_professionnel"),
    ]

    migrate_to = [
        ("credit", "0015_abonnement_unicite_essai"),
    ]

    def setUp(self):
        super().setUp()

        executor = MigrationExecutor(connection)

        self.cibles_restauration = (
            executor.loader.graph.leaf_nodes()
        )

        self.addCleanup(self._restaurer_schema)

        executor.migrate(self.migrate_from)

        executor = MigrationExecutor(connection)

        self.anciens_apps = executor.loader.project_state(
            self.migrate_from,
        ).apps

    def _restaurer_schema(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.cibles_restauration)

    def test_migration_sur_table_remplie_conserve_periodes(self):
        Proprietaire = self.anciens_apps.get_model(
            "credit",
            "Proprietaire",
        )

        OffreAbonnement = self.anciens_apps.get_model(
            "credit",
            "OffreAbonnement",
        )

        AncienAbonnement = self.anciens_apps.get_model(
            "credit",
            "Abonnement",
        )

        Utilisateur = (
            Proprietaire._meta
            .get_field("utilisateur")
            .remote_field.model
        )

        utilisateur = Utilisateur.objects.create(
            username="migration_unicite",
            password="!",
            is_active=True,
            is_staff=False,
            is_superuser=False,
        )

        debut = timezone.now() - timedelta(days=5)

        proprietaire = Proprietaire.objects.create(
            utilisateur_id=utilisateur.pk,
            nom="Propriétaire migration",
            email="migration-unicite@example.com",
            email_verifie_le=timezone.now(),
            actif=True,
        )

        Proprietaire.objects.filter(
            pk=proprietaire.pk,
        ).update(cree_le=debut)

        offre_essai = OffreAbonnement.objects.create(
            code="essai",
            nom="Essai migration",
            type_offre="essai",
            prix=Decimal("0"),
            active=True,
        )

        offre_payante = OffreAbonnement.objects.create(
            code="mensuelle-migration",
            nom="Mensuelle migration",
            type_offre="mensuelle",
            prix=Decimal("3000"),
            active=True,
        )

        # Les périodes sont créées avant l'ajout du marqueur.
        essai = AncienAbonnement.objects.create(
            proprietaire_id=proprietaire.pk,
            offre_id=offre_essai.pk,
            nom_offre_applique=offre_essai.nom,
            type_offre_applique="essai",
            prix_applique=Decimal("0"),
            debut_le=debut,
            echeance_le=debut + timedelta(days=22),
            fin_grace_le=debut + timedelta(days=25),
        )

        for numero in range(2):
            debut_payant = debut + timedelta(
                days=22 + numero * 30,
            )

            AncienAbonnement.objects.create(
                proprietaire_id=proprietaire.pk,
                offre_id=offre_payante.pk,
                nom_offre_applique=offre_payante.nom,
                type_offre_applique="mensuelle",
                prix_applique=Decimal("3000"),
                debut_le=debut_payant,
                echeance_le=debut_payant + timedelta(days=30),
                fin_grace_le=debut_payant + timedelta(days=33),
            )

        avant = list(
            AncienAbonnement.objects
            .order_by("pk")
            .values()
        )

        # Applique 0015 sur la table contenant déjà trois périodes.
        executor = MigrationExecutor(connection)
        executor.migrate(self.migrate_to)

        executor = MigrationExecutor(connection)

        nouveaux_apps = executor.loader.project_state(
            self.migrate_to,
        ).apps

        NouvelAbonnement = nouveaux_apps.get_model(
            "credit",
            "Abonnement",
        )

        apres = list(
            NouvelAbonnement.objects
            .order_by("pk")
            .values()
        )

        marqueurs = []

        for ligne in apres:
            marqueurs.append(
                ligne.pop("marqueur_essai"),
            )

        # Tous les champs antérieurs, dont les dates,
        # doivent être strictement conservés.
        self.assertEqual(apres, avant)
        self.assertEqual(marqueurs, [1, None, None])

        # Une insertion directe d'un second essai
        # doit désormais être refusée par la base.
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                NouvelAbonnement.objects.create(
                    proprietaire_id=proprietaire.pk,
                    offre_id=offre_essai.pk,
                    nom_offre_applique=offre_essai.nom,
                    type_offre_applique="essai",
                    prix_applique=Decimal("0"),
                    debut_le=essai.debut_le,
                    echeance_le=essai.echeance_le,
                    fin_grace_le=essai.fin_grace_le,
                )

        self.assertEqual(
            NouvelAbonnement.objects.count(),
            3,
        )