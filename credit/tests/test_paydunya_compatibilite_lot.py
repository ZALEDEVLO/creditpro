"""Tests de régression du lot PayDunya.

Les contrôles de configuration restent sans accès à la base.

Le contrôle de la fonction transactionnelle utilise une base de test
isolée : entrer dans @transaction.atomic nécessite déjà une opération
sur la connexion, même si les arguments sont ensuite refusés.
"""

from django.core.exceptions import ImproperlyConfigured
from django.test import (
    SimpleTestCase,
    TransactionTestCase,
    override_settings,
)

from credit.models import TransactionAbonnement
from credit.paydunya_configuration import (
    attribution_active,
    exiger_paiement_active,
    paiement_active,
)
from credit.transaction_abonnement_services import (
    _exiger_mode_test,
    preparer_transaction_abonnement,
)


SANDBOX = {
    "DEBUG": False,
    "PAYDUNYA_MODE": "test",
    "PAYDUNYA_DEPLOYMENT_ENVIRONMENT": "development",
    "PAYDUNYA_ENABLED": True,
    "PAYDUNYA_TEST_ATTRIBUTION_ENABLED": True,
}


@override_settings(**SANDBOX)
class CompatibiliteSandboxLotTests(SimpleTestCase):
    def test_service_sandbox_nexige_pas_debug(self):
        self.assertEqual(
            exiger_paiement_active(),
            "test",
        )
        self.assertIsNone(
            _exiger_mode_test(),
        )

    def test_interface_et_attribution_sandbox_restent_fermees_sans_debug(
        self,
    ):
        self.assertFalse(
            paiement_active(),
        )
        self.assertFalse(
            attribution_active(),
        )

    def test_sandbox_toujours_interdit_sur_deploiement_production(
        self,
    ):
        with override_settings(
            PAYDUNYA_DEPLOYMENT_ENVIRONMENT="production",
        ):
            with self.assertRaises(ImproperlyConfigured):
                exiger_paiement_active()


@override_settings(**SANDBOX)
class RefusEnvironnementTransactionLotTests(TransactionTestCase):
    def test_none_explicite_refuse_sans_mutation(self):
        avant = list(
            TransactionAbonnement.objects
            .order_by("pk")
            .values()
        )

        with self.assertRaisesMessage(
            ImproperlyConfigured,
            (
                "L'environnement de la transaction "
                "ne correspond pas au deploiement."
            ),
        ):
            preparer_transaction_abonnement(
                proprietaire_id=999999,
                offre_code="offre-fictive",
                environnement=None,
            )

        apres = list(
            TransactionAbonnement.objects
            .order_by("pk")
            .values()
        )

        self.assertEqual(
            apres,
            avant,
            (
                "Un environnement None explicitement fourni "
                "ne doit créer ni modifier de transaction "
                "d'abonnement."
            ),
        )
