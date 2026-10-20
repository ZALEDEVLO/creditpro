"""Tests des vues : services et rendu simulés, aucun réseau réel."""

from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.http import HttpResponse
from django.test import Client, TestCase, override_settings
from django.urls import NoReverseMatch, reverse
from django.utils import timezone

from credit.models import OffreAbonnement, ParametresAbonnement, Proprietaire
from credit.transaction_abonnement_services import preparer_transaction_abonnement


MODULE = "credit.proprietaire_transaction_abonnement_views."


@override_settings(
    DEBUG=True,
    PAYDUNYA_ENABLED=True,
    PAYDUNYA_MODE="test",
    PAYDUNYA_TEST_ATTRIBUTION_ENABLED=False,
)
class VuesAbonnementPayDunyaTests(TestCase):
    def setUp(self):
        utilisateur = get_user_model().objects.create_user(
            username="vues_test", password=None
        )
        self.proprietaire = Proprietaire.objects.create(
            utilisateur=utilisateur,
            nom="Proprietaire TEST",
            email="vues@example.com",
            email_verifie_le=timezone.now(),
        )
        ParametresAbonnement.objects.update_or_create(pk=1, defaults={})
        offre = OffreAbonnement.objects.create(
            code="offre-vues-test",
            nom="Mensuelle TEST",
            type_offre="mensuelle",
            prix=Decimal("1000"),
        )
        self.paiement, _ = preparer_transaction_abonnement(
            proprietaire_id=self.proprietaire.pk,
            offre_code=offre.code,
        )
        self.client.force_login(utilisateur)

        controle = patch(
            MODULE + "_proprietaire_de_la_requete",
            return_value=self.proprietaire,
        )
        controle.start()
        self.addCleanup(controle.stop)

        rendu = patch(MODULE + "render", side_effect=self._rendu)
        self.rendu = rendu.start()
        self.addCleanup(rendu.stop)

        reseau = patch(
            "httpx.Client",
            side_effect=AssertionError("Reseau reel interdit"),
        )
        self.reseau = reseau.start()
        self.addCleanup(reseau.stop)

    def tearDown(self):
        self.reseau.assert_not_called()

    def _rendu(self, request, template, contexte, status=200):
        response = HttpResponse("rendu simule", status=status)
        response.contexte_test = contexte
        return response

    def _url(self, nom):
        return reverse(
            "proprietaire_abonnement:" + nom,
            kwargs={"pk": self.paiement.pk},
        )

    def test_detail_consulte_sans_creation(self):
        response = self.client.get(self._url("transaction_detail"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.contexte_test["paiement"].pk,
            self.paiement.pk,
        )
        self.assertFalse(response.contexte_test["ecritures_autorisees"])

    def test_non_connecte_redirige_connexion(self):
        self.client.logout()
        response = self.client.get(self._url("transaction_detail"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("credit:connexion"), response.url)

    def test_actions_refusent_get(self):
        for nom in (
            "transaction_lancer_paiement",
            "transaction_verifier",
            "transaction_choisir_moyen",
        ):
            with self.subTest(nom=nom):
                self.assertEqual(
                    self.client.get(self._url(nom)).status_code,
                    405,
                )
        self.assertEqual(
            self.client.get(
                reverse("proprietaire_abonnement:transaction_preparer")
            ).status_code,
            405,
        )

    def test_csrf_requis(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.proprietaire.utilisateur)
        self.assertEqual(
            client.post(self._url("transaction_verifier")).status_code,
            403,
        )

    @override_settings(PAYDUNYA_ENABLED=False)
    @patch(MODULE + "preparer_transaction_abonnement")
    def test_preparation_desactivee_ne_cree_pas(self, preparer):
        response = self.client.post(
            reverse("proprietaire_abonnement:transaction_preparer"),
            {"offre_code": "offre-vues-test"},
        )
        self.assertEqual(response.status_code, 503)
        preparer.assert_not_called()

    @patch(MODULE + "preparer_transaction_abonnement")
    def test_preparation_redirige_detail_sans_abonnement_actif(self, preparer):
        preparer.return_value = (self.paiement, False)
        response = self.client.post(
            reverse("proprietaire_abonnement:transaction_preparer"),
            {"offre_code": "offre-vues-test"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, self._url("transaction_detail"))
        preparer.assert_called_once_with(
            proprietaire_id=self.proprietaire.pk,
            offre_code="offre-vues-test",
            environnement="test",
        )

    @patch(
        MODULE + "reverse",
        side_effect=NoReverseMatch("Route IPN absente"),
    )
    @patch(MODULE + "lancer_paiement_abonnement_test")
    def test_lancement_bloque_tant_que_route_ipn_absente(
        self,
        lancer,
        reverse_vue,
    ):
        response = self.client.post(
            self._url("transaction_lancer_paiement")
        )
        self.assertEqual(response.status_code, 503)
        reverse_vue.assert_any_call("proprietaire_abonnement:paydunya_ipn")
        lancer.assert_not_called()
        self.assertFalse(response.contexte_test["lancement_disponible"])
        self.paiement.refresh_from_db()
        self.assertEqual(self.paiement.statut, "preparee")

    @patch(MODULE + "verifier_paiement_abonnement_test")
    def test_retours_get_ne_verifient_ni_ne_modifient(self, verifier):
        for nom in ("transaction_retour", "transaction_annulation"):
            self.assertEqual(
                self.client.get(self._url(nom)).status_code,
                200,
            )
        verifier.assert_not_called()
        self.paiement.refresh_from_db()
        self.assertEqual(self.paiement.statut, "preparee")

    @patch(MODULE + "attribuer_periode_transaction_test")
    @patch(MODULE + "verifier_paiement_abonnement_test")
    def test_verification_payee_sans_attribution_si_option_desactivee(
        self,
        verifier,
        attribuer,
    ):
        self.paiement.statut = "payee"
        verifier.return_value = (self.paiement, True)
        response = self.client.post(self._url("transaction_verifier"))
        self.assertEqual(response.status_code, 302)
        attribuer.assert_not_called()

    @override_settings(PAYDUNYA_TEST_ATTRIBUTION_ENABLED=True)
    @patch(MODULE + "attribuer_periode_transaction_test")
    @patch(MODULE + "verifier_paiement_abonnement_test")
    def test_verification_payee_appelle_attribution_si_autorisee(
        self,
        verifier,
        attribuer,
    ):
        self.paiement.statut = "payee"
        verifier.return_value = (self.paiement, True)
        response = self.client.post(self._url("transaction_verifier"))
        self.assertEqual(response.status_code, 302)
        attribuer.assert_called_once_with(
            proprietaire_id=self.proprietaire.pk,
            transaction_id=self.paiement.pk,
        )

    @patch(MODULE + "verifier_paiement_abonnement_test")
    def test_transaction_autre_proprietaire_inaccessible(self, verifier):
        utilisateur = get_user_model().objects.create_user(
            username="autre_vues", password=None
        )
        autre = Proprietaire.objects.create(
            utilisateur=utilisateur,
            nom="Autre",
            email="autre-vues@example.com",
            email_verifie_le=timezone.now(),
        )
        with patch(
            MODULE + "_proprietaire_de_la_requete",
            return_value=autre,
        ):
            self.assertEqual(
                self.client.post(
                    self._url("transaction_verifier")).status_code,
                404,
            )
        verifier.assert_not_called()
