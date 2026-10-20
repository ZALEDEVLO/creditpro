"""Refus d'attribution lorsque les conditions sandbox ne sont pas reunies.

SimpleTestCase interdit la base : un acces avant le refus fait echouer le test.
Les assertions portent sur le comportement, pas une ancienne phrase exacte.
"""
import uuid
from unittest.mock import patch
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, override_settings
from credit.abonnement_attribution_services import attribuer_periode_transaction_test


@override_settings(DEBUG=True, PAYDUNYA_MODE="test", PAYDUNYA_ENABLED=False,
                   PAYDUNYA_TEST_ATTRIBUTION_ENABLED=False)
class AttributionAutomatiqueDesactiveeTests(SimpleTestCase):
    def setUp(self):
        garde = patch("httpx.Client",
                      side_effect=AssertionError("Reseau interdit"))
        mock = garde.start()
        self.addCleanup(garde.stop)
        self.addCleanup(mock.assert_not_called)

    def _refuser(self, proprietaire_id=1, transaction_id=None):
        if transaction_id is None:
            transaction_id = uuid.uuid4()
        with self.assertRaises(ImproperlyConfigured) as erreur:
            attribuer_periode_transaction_test(
                proprietaire_id=proprietaire_id, transaction_id=transaction_id,
            )
        self.assertTrue(str(erreur.exception).strip())
        return str(erreur.exception)

    def test_attribution_refusee_sans_acces_base(self):
        self._refuser()

    @override_settings(PAYDUNYA_ENABLED=True, PAYDUNYA_TEST_ATTRIBUTION_ENABLED=False)
    def test_option_attribution_desactivee_refuse_avant_base(self):
        self._refuser()

    def test_identifiants_absents_refuses_sans_acces_base(self):
        with self.assertRaises(ImproperlyConfigured):
            attribuer_periode_transaction_test(
                proprietaire_id=None, transaction_id=None)

    def test_identifiants_invalides_refuses_sans_acces_base(self):
        for proprietaire_id, transaction_id in (("", ""), ("invalide", "invalide"), (0, 0), (-1, -1)):
            with self.subTest(proprietaire_id=proprietaire_id, transaction_id=transaction_id):
                self._refuser(proprietaire_id, transaction_id)

    def test_appels_repetes_restent_refuses_sans_acces_base(self):
        identifiant = uuid.uuid4()
        for tentative in range(3):
            with self.subTest(tentative=tentative):
                self._refuser(1, identifiant)

    @override_settings(PAYDUNYA_ENABLED=False, PAYDUNYA_TEST_ATTRIBUTION_ENABLED=True)
    def test_integration_desactivee_refuse_meme_option_attribution_active(self):
        self._refuser()

    @override_settings(DEBUG=False, PAYDUNYA_ENABLED=True, PAYDUNYA_TEST_ATTRIBUTION_ENABLED=True)
    def test_debug_desactive_refuse_meme_options_actives(self):
        self._refuser()

    def test_message_ne_contient_pas_les_identifiants_fournis(self):
        proprietaire_id = "PROPRIETAIRE-FICTIF-CONFIDENTIEL"
        transaction_id = "TRANSACTION-FICTIVE-CONFIDENTIELLE"
        message = self._refuser(proprietaire_id, transaction_id)
        self.assertNotIn(proprietaire_id, message)
        self.assertNotIn(transaction_id, message)
