"""Tests du lot PayDunya live.

Les réponses du prestataire sont simulées.
Aucun paiement réel ne doit être effectué pendant ces tests.
"""

import hashlib
from decimal import Decimal
from unittest.mock import patch
from urllib.parse import urlencode

from django.contrib.auth import get_user_model
from django.core.exceptions import (
    ImproperlyConfigured,
    ValidationError,
)
from django.test import (
    SimpleTestCase,
    TransactionTestCase,
    override_settings,
)
from django.urls import reverse
from django.utils import timezone

from credit.abonnement_attribution_services import (
    attribuer_periode_transaction,
)
from credit.models import (
    Abonnement,
    OffreAbonnement,
    ParametresAbonnement,
    Proprietaire,
)
from credit.paydunya_configuration import (
    attribution_active,
    environnement_configure,
    mode_configure,
)
from credit.paydunya_protocol import (
    liens_facture,
    token_valide,
)
from credit.paydunya_services import (
    ErreurPayDunya,
    _configuration,
)
from credit.paydunya_verification_services import (
    verifier_paiement_abonnement,
)
from credit.transaction_abonnement_services import (
    preparer_transaction_abonnement,
)


# Identifiants entièrement fictifs, réservés aux tests.
LIVE = {
    "DEBUG": False,
    "PAYDUNYA_MODE": "live",
    "PAYDUNYA_DEPLOYMENT_ENVIRONMENT": "production",
    "PAYDUNYA_ENABLED": True,
    "PAYDUNYA_TEST_ATTRIBUTION_ENABLED": False,
    "PAYDUNYA_LIVE_ATTRIBUTION_ENABLED": True,
    "PAYDUNYA_MASTER_KEY": "master_factice_pour_tests",
    "PAYDUNYA_PRIVATE_KEY": "live_private_factice_pour_tests",
    "PAYDUNYA_TOKEN": "token_factice_pour_tests",
    "PAYDUNYA_PUBLIC_BASE_URL": "https://www.creditprogestion.com",
}


@override_settings(**LIVE)
class ConfigurationLiveLotTests(SimpleTestCase):
    def test_environnement_live_est_production(self):
        self.assertEqual(
            mode_configure(),
            "live",
        )
        self.assertEqual(
            environnement_configure(),
            "production",
        )

    def test_attribution_live_independante_du_sandbox(self):
        self.assertTrue(attribution_active())

        with override_settings(
            PAYDUNYA_LIVE_ATTRIBUTION_ENABLED=False,
            PAYDUNYA_TEST_ATTRIBUTION_ENABLED=True,
        ):
            self.assertFalse(attribution_active())

    def test_debug_interdit_en_live(self):
        with override_settings(DEBUG=True):
            with self.assertRaises(ImproperlyConfigured):
                mode_configure()

    def test_sandbox_interdit_sur_deploiement_production(self):
        with override_settings(PAYDUNYA_MODE="test"):
            with self.assertRaises(ImproperlyConfigured):
                mode_configure()

    def test_identifiant_sandbox_rejete_en_live(self):
        self.assertFalse(
            token_valide(
                "test_facture",
                "live",
            )
        )
        self.assertTrue(
            token_valide(
                "facture_live_fictive",
                "live",
            )
        )

    def test_lien_externe_ou_sandbox_pas_autorise(self):
        urls = liens_facture(
            "facture_live_fictive",
            "live",
        )

        self.assertNotIn(
            (
                "https://evil.example/checkout/invoice/"
                "facture_live_fictive"
            ),
            urls,
        )
        self.assertNotIn(
            (
                "https://app.paydunya.com/sandbox-checkout/invoice/"
                "facture_live_fictive"
            ),
            urls,
        )


@override_settings(**LIVE)
class AttributionLiveLotTests(TransactionTestCase):
    def setUp(self):
        # Toute requête HTTP non simulée fait échouer le test.
        interdit = patch(
            "httpx.Client.request",
            side_effect=AssertionError(
                "Reseau interdit pendant les tests"
            ),
        )
        interdit.start()
        self.addCleanup(interdit.stop)

        utilisateur = get_user_model().objects.create_user(
            username="proprietaire_lot_live",
            password="mot-de-passe-test-uniquement",
            email="proprietaire@example.com",
        )

        self.proprietaire = Proprietaire.objects.create(
            utilisateur=utilisateur,
            nom="Proprietaire de test",
            email="proprietaire@example.com",
            email_verifie_le=timezone.now(),
        )

        ParametresAbonnement.objects.update_or_create(
            pk=1,
            defaults={
                "essai_active": False,
            },
        )

        self.offre = OffreAbonnement.objects.create(
            code="mensuelle-lot-live",
            nom="Mensuelle de test",
            type_offre="mensuelle",
            prix=3000,
        )

        self.paiement, _ = preparer_transaction_abonnement(
            proprietaire_id=self.proprietaire.pk,
            offre_code=self.offre.code,
        )

        self.paiement.statut = "en_attente"
        self.paiement.reference_prestataire = (
            "facture_live_fictive"
        )
        self.paiement.facture_creee_le = timezone.now()
        self.paiement.url_paiement = (
            "https://app.paydunya.com/checkout/invoice/"
            "facture_live_fictive"
        )
        self.paiement.save()

    def resultat(self, **changements):
        resultat = {
            "token": self.paiement.reference_prestataire,
            "mode": "live",
            "statut": "completed",
            "montant": Decimal("3000"),
            "transaction_id": str(self.paiement.pk),
            "response_code": "00",
            "url_recu": (
                "https://paydunya.com/checkout/receipt/pdf/"
                "facture_live_fictive.pdf"
            ),
        }
        resultat.update(changements)
        return resultat

    def verifier(self, **changements):
        with patch(
            (
                "credit.paydunya_verification_services."
                "consulter_facture_sandbox"
            ),
            return_value=self.resultat(**changements),
        ):
            return verifier_paiement_abonnement(
                proprietaire_id=self.proprietaire.pk,
                transaction_id=self.paiement.pk,
            )

    def attribuer(self):
        return attribuer_periode_transaction(
            proprietaire_id=self.proprietaire.pk,
            transaction_id=self.paiement.pk,
        )

    def test_paiement_confirme_attribue_une_seule_periode(self):
        self.verifier()

        periode, cree = self.attribuer()

        self.assertTrue(cree)

        deuxieme, cree = self.attribuer()

        self.assertFalse(cree)
        self.assertEqual(
            periode.pk,
            deuxieme.pk,
        )
        self.assertEqual(
            Abonnement.objects.filter(
                proprietaire=self.proprietaire,
            ).count(),
            1,
        )
        self.assertEqual(
            periode.prix_applique,
            Decimal("3000"),
        )
        self.assertGreater(
            periode.echeance_le,
            periode.debut_le,
        )

    def test_pending_nattribue_pas(self):
        self.verifier(statut="pending")

        with self.assertRaises(ValidationError):
            self.attribuer()

        self.assertFalse(
            Abonnement.objects.filter(
                proprietaire=self.proprietaire,
            ).exists()
        )

    def test_montant_different_refuse(self):
        with self.assertRaises(ErreurPayDunya):
            self.verifier(
                montant=Decimal("1"),
            )

        self.paiement.refresh_from_db()

        self.assertTrue(
            self.paiement.a_verifier,
        )
        self.assertIsNone(
            self.paiement.abonnement_id,
        )

    def test_mauvais_mode_refuse(self):
        with self.assertRaises(ErreurPayDunya):
            self.verifier(
                mode="test",
            )

    def test_mauvaise_reference_refusee(self):
        with self.assertRaises(ErreurPayDunya):
            self.verifier(
                transaction_id=(
                    "00000000-0000-0000-0000-000000000000"
                ),
            )

    def test_attribution_desactivee_ne_cree_rien(self):
        self.verifier()

        with override_settings(
            PAYDUNYA_LIVE_ATTRIBUTION_ENABLED=False,
        ):
            with self.assertRaises(ImproperlyConfigured):
                self.attribuer()

        self.assertFalse(
            Abonnement.objects.filter(
                proprietaire=self.proprietaire,
            ).exists()
        )

    def test_ipn_live_declenche_attribution_et_supporte_repetition(
        self,
    ):
        donnees = {
            "data[hash]": hashlib.sha512(
                LIVE["PAYDUNYA_MASTER_KEY"].encode("utf-8")
            ).hexdigest(),
            "data[mode]": "live",
            "data[status]": "completed",
            "data[response_code]": "00",
            "data[invoice][token]": (
                self.paiement.reference_prestataire
            ),
            "data[custom_data][transaction_abonnement_id]": (
                str(self.paiement.pk)
            ),
        }

        with patch(
            (
                "credit.paydunya_verification_services."
                "consulter_facture_sandbox"
            ),
            return_value=self.resultat(),
        ):
            for _ in range(2):
                response = self.client.post(
                    reverse(
                        "proprietaire_abonnement:paydunya_ipn"
                    ),
                    data=urlencode(donnees),
                    content_type=(
                        "application/x-www-form-urlencoded"
                    ),
                )

                self.assertEqual(
                    response.status_code,
                    200,
                    response.content.decode(
                        "utf-8",
                        errors="replace",
                    ),
                )

        self.assertEqual(
            Abonnement.objects.filter(
                proprietaire=self.proprietaire,
            ).count(),
            1,
        )

    def test_ipn_mauvais_hash_refuse(self):
        donnees = {
            "data[hash]": "0" * 128,
            "data[mode]": "live",
            "data[status]": "completed",
            "data[response_code]": "00",
            "data[invoice][token]": (
                self.paiement.reference_prestataire
            ),
        }

        response = self.client.post(
            reverse(
                "proprietaire_abonnement:paydunya_ipn"
            ),
            data=urlencode(donnees),
            content_type=(
                "application/x-www-form-urlencoded"
            ),
        )

        self.assertEqual(
            response.status_code,
            403,
            response.content.decode(
                "utf-8",
                errors="replace",
            ),
        )
        self.assertFalse(
            Abonnement.objects.filter(
                proprietaire=self.proprietaire,
            ).exists()
        )

    def test_cle_privee_sandbox_refusee(self):
        with override_settings(
            PAYDUNYA_PRIVATE_KEY="test_private_factice",
        ):
            with self.assertRaises(ImproperlyConfigured):
                _configuration()
