"""IPN simules : aucune requete au prestataire."""
import hashlib
import json
from decimal import Decimal
from urllib.parse import urlencode
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import Client, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from credit.models import Abonnement, EvenementIPNAbonnement, OffreAbonnement, ParametresAbonnement, Proprietaire
from credit.paydunya_services import ErreurPayDunya
from credit.transaction_abonnement_services import preparer_transaction_abonnement

MODULE = "credit.paydunya_ipn_views."


@override_settings(DEBUG=True, PAYDUNYA_ENABLED=True, PAYDUNYA_MODE="test",
                   PAYDUNYA_MASTER_KEY="master-fictive-ipn", PAYDUNYA_TEST_ATTRIBUTION_ENABLED=False)
class IPNAbonnementSandboxTests(TransactionTestCase):
    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        reseau = patch("httpx.Client", side_effect=AssertionError(
            "Reseau reel interdit"))
        self.reseau = reseau.start()
        self.addCleanup(reseau.stop)
        api = patch(MODULE + "verifier_paiement_abonnement_test")
        self.verifier = api.start()
        self.addCleanup(api.stop)
        attribution = patch(MODULE + "attribuer_periode_transaction_test")
        self.attribuer = attribution.start()
        self.addCleanup(attribution.stop)
        user = get_user_model().objects.create_user(username="ipn_test", password=None)
        owner = Proprietaire.objects.create(
            utilisateur=user, nom="IPN TEST", email="ipn@example.com", email_verifie_le=timezone.now(),
        )
        ParametresAbonnement.objects.update_or_create(pk=1, defaults={})
        offre = OffreAbonnement.objects.create(
            code="offre-ipn-test", nom="Mensuelle", type_offre="mensuelle", prix=Decimal("1000"),
        )
        self.paiement, _ = preparer_transaction_abonnement(
            proprietaire_id=owner.pk, offre_code=offre.code)
        self.paiement.statut = "en_attente"
        self.paiement.reference_prestataire = "test_ipn_simulee"
        self.paiement.save(update_fields=["statut", "reference_prestataire"])
        self.verifier.return_value = (self.paiement, False)
        self.url = reverse("proprietaire_abonnement:paydunya_ipn")
        self.donnees = {
            "data[hash]": hashlib.sha512(b"master-fictive-ipn").hexdigest(),
            "data[mode]": "test", "data[response_code]": "00",
            "data[status]": "completed", "data[invoice][token]": "test_ipn_simulee",
            "data[custom_data][transaction_abonnement_id]": str(self.paiement.pk),
        }

    def tearDown(self):
        self.reseau.assert_not_called()

    def _post(self, donnees=None):
        return self.client.post(self.url, urlencode(self.donnees if donnees is None else donnees),
                                content_type="application/x-www-form-urlencoded")

    def test_get_refuse(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)

    def test_notification_valide_sans_session_ni_csrf(self):
        self.assertEqual(self._post().status_code, 200)
        self.verifier.assert_called_once_with(
            proprietaire_id=self.paiement.proprietaire_id, transaction_id=self.paiement.pk)
        evenement = EvenementIPNAbonnement.objects.get()
        self.assertEqual(evenement.resultat, "traite")
        self.assertIsNotNone(evenement.traite_le)
        self.paiement.refresh_from_db()
        self.assertEqual(self.paiement.statut, "en_attente")
        self.assertFalse(Abonnement.objects.exists())

    def test_hash_incorrect_refuse_sans_evenement(self):
        self.donnees["data[hash]"] = "0" * 128
        self.assertEqual(self._post().status_code, 403)
        self.verifier.assert_not_called()
        self.assertFalse(EvenementIPNAbonnement.objects.exists())

    def test_mode_live_refuse(self):
        self.donnees["data[mode]"] = "live"
        self.assertEqual(self._post().status_code, 400)
        self.verifier.assert_not_called()

    def test_reference_incoherente_refusee(self):
        self.donnees["data[custom_data][transaction_abonnement_id]"] = "00000000-0000-0000-0000-000000000000"
        self.assertEqual(self._post().status_code, 400)
        self.verifier.assert_not_called()

    def test_ipn_avant_enregistrement_token_ne_rattache_rien(self):
        self.paiement.reference_prestataire = None
        self.paiement.statut = "creation_en_cours"
        self.paiement.save(update_fields=["reference_prestataire", "statut"])
        self.assertEqual(self._post().status_code, 503)
        self.verifier.assert_not_called()
        self.paiement.refresh_from_db()
        self.assertIsNone(self.paiement.reference_prestataire)

    def test_erreur_verification_journalisee(self):
        self.verifier.side_effect = ErreurPayDunya("reseau_indisponible")
        self.assertEqual(self._post().status_code, 503)
        evenement = EvenementIPNAbonnement.objects.get()
        self.assertEqual(evenement.resultat, "a_verifier")
        self.assertIsNotNone(evenement.traite_le)

    def test_repetition_reverifie_sans_attribuer_sur_statut_annonce(self):
        self.assertEqual(self._post().status_code, 200)
        self.assertEqual(self._post().status_code, 200)
        self.assertEqual(self.verifier.call_count, 2)
        self.assertEqual(EvenementIPNAbonnement.objects.count(), 2)
        self.attribuer.assert_not_called()

    @override_settings(PAYDUNYA_TEST_ATTRIBUTION_ENABLED=True)
    def test_attribution_uniquement_si_api_confirme(self):
        self.paiement.statut = "payee"
        self.assertEqual(self._post().status_code, 200)
        self.attribuer.assert_called_once_with(
            proprietaire_id=self.paiement.proprietaire_id, transaction_id=self.paiement.pk)

    @override_settings(PAYDUNYA_TEST_ATTRIBUTION_ENABLED=True)
    def test_attribution_bloquee_conserve_evenement_a_verifier(self):
        self.paiement.statut = "payee"
        self.attribuer.side_effect = ValidationError("Periode future")
        self.assertEqual(self._post().status_code, 200)
        self.assertEqual(
            EvenementIPNAbonnement.objects.get().resultat, "a_verifier")

    @override_settings(PAYDUNYA_ENABLED=False)
    def test_ipn_desactive(self):
        self.assertEqual(self._post().status_code, 503)
        self.verifier.assert_not_called()

    def test_json_brut_non_accepte(self):
        response = self.client.post(
            self.url, "{}", content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.verifier.assert_not_called()

    def test_champ_data_json_dans_formulaire_accepte(self):
        data = {
            "hash": self.donnees["data[hash]"], "mode": "test", "response_code": "00",
            "status": "completed", "invoice": {"token": "test_ipn_simulee"},
            "custom_data": {"transaction_abonnement_id": str(self.paiement.pk)},
        }
        self.assertEqual(self._post(
            {"data": json.dumps(data)}).status_code, 200)

    def test_champ_duplique_refuse(self):
        paires = list(self.donnees.items()) + \
            [("data[invoice][token]", "test_autre")]
        self.assertEqual(self._post(paires).status_code, 400)
        self.verifier.assert_not_called()
