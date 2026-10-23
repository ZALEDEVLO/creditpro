"""Tests unitaires de selection du prestataire, sans base ni reseau."""
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from credit import commande_abonnement_services as services


class SelectionPrestataireCommandeTests(SimpleTestCase):
    def setUp(self):
        self.proprietaire = SimpleNamespace(pk=1, email="proprietaire@example.com")
        self.commande = SimpleNamespace(
            proprietaire_id=1,
            offre_id=2,
            nom_offre_applique="Mensuelle",
            type_offre_applique="mensuelle",
            montant=Decimal("3000"),
            devise="XOF",
            environnement="test",
            full_clean=Mock(),
        )
        self.contexte = patch.object(services, "_exiger_transaction")
        self.contexte.start()
        self.addCleanup(self.contexte.stop)
        self.confirmation = patch.object(
            services, "_commande_a_paiement_confirme", return_value=False,
        )
        self.confirme = self.confirmation.start()
        self.addCleanup(self.confirmation.stop)
        self.construction = patch.object(services, "TransactionAbonnement")
        self.modele = self.construction.start()
        self.addCleanup(self.construction.stop)

    def test_appel_historique_conserve_paydunya(self):
        services._creer_tentative_commande_verrouillee(
            self.commande, self.proprietaire,
        )
        self.assertEqual(self.modele.call_args.kwargs["prestataire"], "paydunya")

    def test_appel_paytech_renseigne_explicitement_le_prestataire(self):
        paiement = services._creer_tentative_commande_verrouillee(
            self.commande, self.proprietaire, prestataire="paytech",
        )
        self.assertEqual(self.modele.call_args.kwargs["prestataire"], "paytech")
        self.assertEqual(self.modele.call_args.kwargs["montant"], Decimal("3000"))
        self.assertEqual(self.modele.call_args.kwargs["statut"], "preparee")
        paiement.full_clean.assert_called_once_with()
        paiement.save.assert_called_once_with(force_insert=True)

    def test_prestataire_inconnu_refuse_avant_creation(self):
        with self.assertRaises(ValidationError) as erreur:
            services._creer_tentative_commande_verrouillee(
                self.commande, self.proprietaire, prestataire="inconnu",
            )
        self.assertEqual(erreur.exception.code, "prestataire_invalide")
        self.modele.assert_not_called()

    def test_autre_proprietaire_refuse_avant_creation(self):
        autre = SimpleNamespace(pk=99, email="autre@example.com")
        with self.assertRaises(ValidationError) as erreur:
            services._creer_tentative_commande_verrouillee(
                self.commande, autre, prestataire="paytech",
            )
        self.assertEqual(erreur.exception.code, "commande_non_correspondante")
        self.modele.assert_not_called()

    def test_commande_deja_payee_refusee_avant_creation(self):
        self.confirme.return_value = True
        with self.assertRaises(ValidationError) as erreur:
            services._creer_tentative_commande_verrouillee(
                self.commande, self.proprietaire, prestataire="paytech",
            )
        self.assertEqual(erreur.exception.code, "paiement_deja_confirme")
        self.modele.assert_not_called()
