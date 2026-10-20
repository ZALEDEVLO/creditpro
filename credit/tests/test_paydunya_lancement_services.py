"""Tests du lancement avec prestataire simule, jamais de requete reelle."""
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import connection, transaction
from django.test import TransactionTestCase, override_settings
from django.utils import timezone

from credit.models import Abonnement, OffreAbonnement, ParametresAbonnement, Proprietaire
from credit.paydunya_services import ErreurPayDunya
from credit.paydunya_lancement_services import lancer_paiement_abonnement_test
from credit.transaction_abonnement_services import preparer_transaction_abonnement


@override_settings(
    PAYDUNYA_ENABLED=True, PAYDUNYA_MODE="test",
    PAYDUNYA_TEST_ATTRIBUTION_ENABLED=False,
    PAYDUNYA_MASTER_KEY="cle-fictive-test",
    PAYDUNYA_PRIVATE_KEY="cle-privee-fictive-test",
    PAYDUNYA_TOKEN="token-api-fictif-test",
    PAYDUNYA_SANDBOX_API_BASE_URL="https://app.paydunya.com/sandbox-api/v1",
    PAYDUNYA_PUBLIC_BASE_URL="https://creditpro-test.example.com",
    PAYDUNYA_STORE_NAME="CreditPro TEST",
)
class LancementAbonnementSandboxTests(TransactionTestCase):
    def setUp(self):
        reseau = patch("httpx.Client", side_effect=AssertionError(
            "Reseau reel interdit"))
        self.reseau = reseau.start()
        self.addCleanup(reseau.stop)
        utilisateur = get_user_model().objects.create_user(
            username="lancement_test", password=None)
        self.proprietaire = Proprietaire.objects.create(
            utilisateur=utilisateur, nom="Proprietaire TEST",
            email="proprietaire@example.com", email_verifie_le=timezone.now(),
        )
        ParametresAbonnement.objects.update_or_create(pk=1, defaults={})
        offre = OffreAbonnement.objects.create(
            code="mensuelle-lancement-test", nom="Mensuelle TEST",
            type_offre="mensuelle", prix=Decimal("1000"),
        )
        self.paiement, _ = preparer_transaction_abonnement(
            proprietaire_id=self.proprietaire.pk, offre_code=offre.code,
        )
        self.arguments = {
            "proprietaire_id": self.proprietaire.pk,
            "transaction_id": self.paiement.pk,
            "callback_url": "https://creditpro-test.example.com/ipn/",
            "return_url": "https://creditpro-test.example.com/retour/",
            "cancel_url": "https://creditpro-test.example.com/annulation/",
        }
        self.resultat = {
            "token": "test_facture_simulee",
            "url_paiement": "https://paydunya.com/sandbox-checkout/invoice/test_facture_simulee",
            "response_code": "00",
        }

    def tearDown(self):
        self.reseau.assert_not_called()

    def _appel(self):
        return lancer_paiement_abonnement_test(**self.arguments)

    @patch("credit.paydunya_lancement_services.creer_facture_sandbox")
    def test_succes_reserve_avant_appel_hors_transaction(self, api):
        def reponse(**kwargs):
            self.assertFalse(connection.in_atomic_block)
            self.paiement.refresh_from_db()
            self.assertEqual(self.paiement.statut, "creation_en_cours")
            self.assertEqual(kwargs["montant"], Decimal("1000"))
            return self.resultat
        api.side_effect = reponse
        paiement, existante = self._appel()
        self.assertFalse(existante)
        self.assertEqual(paiement.statut, "en_attente")
        self.assertEqual(paiement.reference_prestataire,
                         self.resultat["token"])
        self.assertIsNotNone(paiement.facture_creee_le)
        self.assertFalse(Abonnement.objects.exists())
        api.assert_called_once()

    @patch("credit.paydunya_lancement_services.creer_facture_sandbox")
    def test_second_appel_reutilise_facture(self, api):
        api.return_value = self.resultat
        self._appel()
        paiement, existante = self._appel()
        self.assertTrue(existante)
        self.assertEqual(paiement.reference_prestataire,
                         self.resultat["token"])
        api.assert_called_once()

    @patch("credit.paydunya_lancement_services.creer_facture_sandbox")
    def test_erreur_reseau_bloque_relance(self, api):
        api.side_effect = ErreurPayDunya(
            "reseau_indisponible", creation_incertaine=True)
        with self.assertRaises(ErreurPayDunya):
            self._appel()
        self.paiement.refresh_from_db()
        self.assertTrue(self.paiement.creation_resultat_incertain)
        self.assertTrue(self.paiement.a_verifier)
        self.assertEqual(self.paiement.statut, "creation_en_cours")
        with self.assertRaises(ValidationError):
            self._appel()
        api.assert_called_once()

    @patch("credit.paydunya_lancement_services.creer_facture_sandbox")
    def test_token_recupere_conserve_si_lien_refuse(self, api):
        api.side_effect = ErreurPayDunya(
            "lien_creation_inattendu", creation_incertaine=True,
            token_recupere="test_facture_a_examiner",
        )
        with self.assertRaises(ErreurPayDunya):
            self._appel()
        self.paiement.refresh_from_db()
        self.assertEqual(self.paiement.reference_prestataire,
                         "test_facture_a_examiner")
        self.assertTrue(self.paiement.a_verifier)
        self.assertEqual(self.paiement.url_paiement, "")

    @override_settings(PAYDUNYA_ENABLED=False)
    @patch("credit.paydunya_lancement_services.creer_facture_sandbox")
    def test_integration_desactivee_refuse_sans_modification(self, api):
        with self.assertRaises(ImproperlyConfigured):
            self._appel()
        self.paiement.refresh_from_db()
        self.assertEqual(self.paiement.statut, "preparee")
        api.assert_not_called()

    @patch("credit.paydunya_lancement_services.creer_facture_sandbox")
    def test_refus_si_creation_deja_en_cours(self, api):
        self.paiement.statut = "creation_en_cours"
        self.paiement.save(update_fields=["statut"])
        with self.assertRaises(ValidationError):
            self._appel()
        api.assert_not_called()

    @patch("credit.paydunya_lancement_services.creer_facture_sandbox")
    def test_url_exterieure_refusee_avant_reservation(self, api):
        self.arguments["callback_url"] = "https://autre.example.com/ipn/"
        with self.assertRaises(ImproperlyConfigured):
            self._appel()
        self.paiement.refresh_from_db()
        self.assertEqual(self.paiement.statut, "preparee")
        api.assert_not_called()

    @patch("credit.paydunya_lancement_services.creer_facture_sandbox")
    def test_appel_dans_atomic_refuse(self, api):
        with transaction.atomic():
            with self.assertRaises(ImproperlyConfigured):
                self._appel()
        api.assert_not_called()
