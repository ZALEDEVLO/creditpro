"""Verification du paiement avec reponses simulees."""
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import connection
from django.test import TransactionTestCase, override_settings
from django.utils import timezone

from credit.models import (
    Abonnement, NotificationAbonnement, OffreAbonnement,
    ParametresAbonnement, Proprietaire,
)
from credit.paydunya_services import ErreurPayDunya
from credit.paydunya_verification_services import verifier_paiement_abonnement_test
from credit.transaction_abonnement_services import preparer_transaction_abonnement


@override_settings(
    PAYDUNYA_ENABLED=True, PAYDUNYA_MODE="test",
    PAYDUNYA_TEST_ATTRIBUTION_ENABLED=False,
    PAYDUNYA_MASTER_KEY="cle-fictive", PAYDUNYA_PRIVATE_KEY="privee-fictive",
    PAYDUNYA_TOKEN="token-api-fictif",
    PAYDUNYA_SANDBOX_API_BASE_URL="https://app.paydunya.com/sandbox-api/v1",
)
class VerificationAbonnementSandboxTests(TransactionTestCase):
    def setUp(self):
        reseau = patch("httpx.Client", side_effect=AssertionError(
            "Reseau reel interdit"))
        self.reseau = reseau.start()
        self.addCleanup(reseau.stop)
        api = patch(
            "credit.paydunya_verification_services.consulter_facture_sandbox")
        self.api = api.start()
        self.addCleanup(api.stop)
        utilisateur = get_user_model().objects.create_user(
            username="verification_test", password=None)
        self.proprietaire = Proprietaire.objects.create(
            utilisateur=utilisateur, nom="Proprietaire TEST", email="test@example.com",
            email_verifie_le=timezone.now(),
        )
        ParametresAbonnement.objects.update_or_create(pk=1, defaults={})
        offre = OffreAbonnement.objects.create(
            code="offre-verification-test", nom="Mensuelle TEST",
            type_offre="mensuelle", prix=Decimal("1000"),
        )
        self.paiement, _ = preparer_transaction_abonnement(
            proprietaire_id=self.proprietaire.pk, offre_code=offre.code,
        )
        self.paiement.statut = "en_attente"
        self.paiement.reference_prestataire = "test_verification_simulee"
        self.paiement.save(update_fields=["statut", "reference_prestataire"])
        self.resultat = {
            "token": self.paiement.reference_prestataire, "mode": "test",
            "statut": "completed", "montant": Decimal("1000"),
            "transaction_id": str(self.paiement.pk),
            "url_recu": "", "response_code": "00",
        }
        self.api.return_value = self.resultat

    def tearDown(self):
        self.reseau.assert_not_called()

    def _verifier(self):
        return verifier_paiement_abonnement_test(
            proprietaire_id=self.proprietaire.pk, transaction_id=self.paiement.pk,
        )

    def test_completed_confirme_sans_attribution(self):
        def consulter(**kwargs):
            self.assertFalse(connection.in_atomic_block)
            self.assertEqual(
                kwargs["token"], self.paiement.reference_prestataire)
            return self.resultat
        self.api.side_effect = consulter
        paiement, nouveau = self._verifier()
        self.assertTrue(nouveau)
        self.assertEqual(paiement.statut, "payee")
        self.assertIsNotNone(paiement.paiement_confirme_le)
        self.assertEqual(paiement.montant_verifie, Decimal("1000"))
        self.assertIsNone(paiement.abonnement_id)
        self.assertFalse(Abonnement.objects.exists())

    def test_double_verification_ne_duplique_pas_notification(self):
        paiement, _ = self._verifier()
        date = paiement.paiement_confirme_le
        paiement, nouveau = self._verifier()
        self.assertFalse(nouveau)
        self.assertEqual(paiement.paiement_confirme_le, date)
        self.assertEqual(NotificationAbonnement.objects.filter(
            transaction=paiement, type_notification="paiement_confirme",
        ).count(), 1)

    def test_pending_ne_confirme_pas(self):
        self.resultat["statut"] = "pending"
        paiement, nouveau = self._verifier()
        self.assertFalse(nouveau)
        self.assertEqual(paiement.statut, "en_attente")
        self.assertIsNone(paiement.paiement_confirme_le)
        self.assertFalse(NotificationAbonnement.objects.exists())

    def test_montant_different_bloque_confirmation(self):
        self.resultat["montant"] = Decimal("999")
        with self.assertRaises(ErreurPayDunya):
            self._verifier()
        self.paiement.refresh_from_db()
        self.assertEqual(self.paiement.statut, "en_attente")
        self.assertTrue(self.paiement.a_verifier)
        self.assertIsNone(self.paiement.paiement_confirme_le)

    def test_mode_different_bloque_confirmation(self):
        self.resultat["mode"] = "live"
        with self.assertRaises(ErreurPayDunya):
            self._verifier()
        self.paiement.refresh_from_db()
        self.assertTrue(self.paiement.a_verifier)
        self.assertIsNone(self.paiement.paiement_confirme_le)

    def test_reference_locale_differente_bloque_confirmation(self):
        self.resultat["transaction_id"] = "00000000-0000-0000-0000-000000000000"
        with self.assertRaises(ErreurPayDunya):
            self._verifier()
        self.paiement.refresh_from_db()
        self.assertTrue(self.paiement.a_verifier)
        self.assertIsNone(self.paiement.paiement_confirme_le)

    def test_token_different_bloque_confirmation(self):
        self.resultat["token"] = "test_autre_facture"
        with self.assertRaises(ErreurPayDunya):
            self._verifier()
        self.paiement.refresh_from_db()
        self.assertTrue(self.paiement.a_verifier)
        self.assertIsNone(self.paiement.paiement_confirme_le)

    def test_erreur_consultation_ne_confirme_pas(self):
        self.api.side_effect = ErreurPayDunya("reseau_indisponible")
        with self.assertRaises(ErreurPayDunya):
            self._verifier()
        self.paiement.refresh_from_db()
        self.assertEqual(self.paiement.statut, "en_attente")
        self.assertTrue(self.paiement.a_verifier)
        self.assertIsNotNone(self.paiement.derniere_verification_le)
        self.assertIsNone(self.paiement.derniere_verification_reussie_le)

    def test_confirmation_ne_regresse_pas_vers_pending(self):
        paiement, _ = self._verifier()
        date = paiement.paiement_confirme_le
        self.resultat["statut"] = "pending"
        with self.assertRaises(ErreurPayDunya):
            self._verifier()
        paiement.refresh_from_db()
        self.assertEqual(paiement.statut, "payee")
        self.assertEqual(paiement.paiement_confirme_le, date)
        self.assertTrue(paiement.a_verifier)

    def test_justificatif_cree_notification_unique(self):
        self.resultat["url_recu"] = (
            "https://paydunya.com/sandbox-checkout/receipt/pdf/test_verification_simulee.pdf"
        )
        self._verifier()
        paiement, _ = self._verifier()
        self.assertEqual(paiement.url_recu, self.resultat["url_recu"])
        self.assertEqual(NotificationAbonnement.objects.filter(
            transaction=paiement, type_notification="recu_disponible",
        ).count(), 1)

    def test_echec_ne_cree_pas_periode(self):
        self.resultat["statut"] = "failed"
        paiement, nouveau = self._verifier()
        self.assertFalse(nouveau)
        self.assertEqual(paiement.statut, "echouee")
        self.assertIsNone(paiement.paiement_confirme_le)
        self.assertFalse(Abonnement.objects.exists())

    @override_settings(PAYDUNYA_ENABLED=False)
    def test_integration_desactivee_refuse(self):
        with self.assertRaises(ImproperlyConfigured):
            self._verifier()
        self.api.assert_not_called()

    def test_mauvais_proprietaire_refuse(self):
        utilisateur = get_user_model().objects.create_user(
            username="autre_verification", password=None)
        autre = Proprietaire.objects.create(
            utilisateur=utilisateur, nom="Autre TEST", email="autre@example.com",
            email_verifie_le=timezone.now(),
        )
        with self.assertRaises(ValidationError):
            verifier_paiement_abonnement_test(
                proprietaire_id=autre.pk, transaction_id=self.paiement.pk,
            )
        self.api.assert_not_called()

    @override_settings(PAYDUNYA_TEST_ATTRIBUTION_ENABLED=True)
    def test_meme_avec_option_attribution_ne_cree_pas_periode(self):
        paiement, _ = self._verifier()
        self.assertEqual(paiement.statut, "payee")
        self.assertIsNone(paiement.abonnement_id)
        self.assertFalse(Abonnement.objects.exists())
