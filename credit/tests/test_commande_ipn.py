import hashlib
from decimal import Decimal
from urllib.parse import urlencode
from uuid import uuid4
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from credit.models import Abonnement, CommandeAbonnement, EvenementIPNAbonnement, NotificationAbonnement, TransactionAbonnement
from credit.tests.test_commande_lancement_attribution import DonneesCommandeMixin, REGLAGES


@override_settings(**{**REGLAGES, "PAYDUNYA_MASTER_KEY": "master-factice-tests-ipn"})
class IPNCommandeTests(DonneesCommandeMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.rendre_facture_connue(self.paiement)
        verification = patch("credit.paydunya_ipn_views.verifier_paiement_abonnement_test",
                             side_effect=self.verification_simulee)
        self.verification = verification.start()
        self.addCleanup(verification.stop)

    def rendre_facture_connue(self, paiement, live=False):
        token = ("live_" if live else "test_") + uuid4().hex
        TransactionAbonnement.objects.filter(pk=paiement.pk).update(
            reference_prestataire=token, statut="en_attente",
            creation_resultat_incertain=False, a_verifier=False, motif_verification="",
        )
        paiement.refresh_from_db()

    def verification_simulee(self, *, proprietaire_id, transaction_id):
        paiement = TransactionAbonnement.objects.get(pk=transaction_id, proprietaire_id=proprietaire_id)
        champs = dict(statut="payee", paiement_confirme_le=paiement.paiement_confirme_le or timezone.now(),
                      statut_prestataire="completed", dernier_code_prestataire="00",
                      montant_verifie=paiement.montant,
                      derniere_verification_reussie_le=timezone.now(), creation_resultat_incertain=False)
        if paiement.motif_verification.startswith(("Creation PayDunya a examiner : ", "Verification PayDunya : ")):
            champs.update(a_verifier=False, motif_verification="")
        TransactionAbonnement.objects.filter(pk=paiement.pk).update(**champs)
        paiement.refresh_from_db()
        return paiement, True

    def poster(self, paiement=None, mauvais_hash=False, live=False):
        paiement = paiement or self.paiement
        paiement.refresh_from_db()
        donnees = {
            "data[hash]": "0" * 128 if mauvais_hash else hashlib.sha512(b"master-factice-tests-ipn").hexdigest(),
            "data[mode]": "live" if live else "test", "data[status]": "completed",
            "data[response_code]": "00", "data[invoice][token]": paiement.reference_prestataire,
            "data[custom_data][transaction_abonnement_id]": str(paiement.pk),
        }
        return self.client.post(reverse("proprietaire_abonnement:paydunya_ipn"),
                                data=urlencode(donnees), content_type="application/x-www-form-urlencoded")

    def test_get_ipn_refuse(self):
        self.assertEqual(self.client.get(reverse("proprietaire_abonnement:paydunya_ipn")).status_code, 405)
        self.verification.assert_not_called()

    def test_hash_invalide_ne_declenche_pas_verification(self):
        self.assertEqual(self.poster(mauvais_hash=True).status_code, 403)
        self.verification.assert_not_called()
        self.assertEqual(Abonnement.objects.count(), 0)

    def test_ipn_verifie_puis_attribue(self):
        response = self.poster()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["code"], "notification_traitee")
        self.verification.assert_called_once()
        self.assertEqual(Abonnement.objects.count(), 1)
        self.paiement.refresh_from_db()
        self.assertEqual(self.paiement.commande.abonnement_id, self.paiement.abonnement_id)
        self.http.assert_not_called()

    def test_ipn_repete_une_seule_periode(self):
        self.poster()
        self.poster()
        self.assertEqual(Abonnement.objects.count(), 1)
        self.assertEqual(EvenementIPNAbonnement.objects.count(), 2)
        self.assertEqual(NotificationAbonnement.objects.filter(type_notification="abonnement_attribue").count(), 1)

    @override_settings(PAYDUNYA_TEST_ATTRIBUTION_ENABLED=False)
    def test_attribution_desactivee_conserve_alerte(self):
        response = self.poster()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["code"], "paiement_confirme_attribution_desactivee")
        self.assertEqual(Abonnement.objects.count(), 0)
        self.paiement.refresh_from_db()
        self.assertEqual(self.paiement.statut, "payee")
        self.assertTrue(self.paiement.a_verifier)
        self.assertEqual(EvenementIPNAbonnement.objects.get().code_diagnostic, "attribution_desactivee")

    def test_reactivation_apres_alerte_permet_attribution(self):
        with override_settings(PAYDUNYA_TEST_ATTRIBUTION_ENABLED=False):
            self.poster()
        response = self.poster()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Abonnement.objects.count(), 1)
        self.paiement.refresh_from_db()
        self.assertFalse(self.paiement.a_verifier)

    def test_deux_paiements_ipn_une_periode_et_alerte_financiere(self):
        nouvelle = self.seconde_tentative()
        self.rendre_facture_connue(self.paiement)
        self.rendre_facture_connue(nouvelle)
        self.poster(self.paiement)
        response = self.poster(nouvelle)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["code"], "paiement_supplementaire")
        nouvelle.refresh_from_db()
        self.assertEqual(nouvelle.statut, "payee")
        self.assertTrue(nouvelle.a_verifier)
        self.assertIsNone(nouvelle.abonnement_id)
        self.assertEqual(Abonnement.objects.count(), 1)
        self.assertTrue(EvenementIPNAbonnement.objects.filter(code_diagnostic="paiement_supplementaire").exists())

    def test_live_attribution_desactivee_signale_traitement_restant(self):
        self.rendre_facture_connue(self.paiement, live=True)
        TransactionAbonnement.objects.filter(pk=self.paiement.pk).update(environnement="production")
        CommandeAbonnement.objects.filter(pk=self.paiement.commande_id).update(environnement="production")
        with override_settings(DEBUG=False, PAYDUNYA_MODE="live",
                               PAYDUNYA_DEPLOYMENT_ENVIRONMENT="production",
                               PAYDUNYA_LIVE_ATTRIBUTION_ENABLED=False):
            response = self.poster(live=True)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["code"], "paiement_confirme_attribution_desactivee")
        self.assertEqual(Abonnement.objects.count(), 0)
