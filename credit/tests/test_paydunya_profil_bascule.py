"""Tests du profil de bascule ferme, sans base et sans reseau."""

import os
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch

from config import paydunya_reglages_bascule as profil


class ProfilBasculePayDunyaTests(unittest.TestCase):
    def test_mode_production_sans_activation(self):
        self.assertEqual(profil.PAYDUNYA_MODE, "live")
        self.assertEqual(
            profil.PAYDUNYA_DEPLOYMENT_ENVIRONMENT, "production"
        )
        self.assertIs(profil.PAYDUNYA_ENABLED, False)
        self.assertIs(profil.PAYDUNYA_TEST_ATTRIBUTION_ENABLED, False)
        self.assertIs(profil.PAYDUNYA_LIVE_ATTRIBUTION_ENABLED, False)

    def test_actions_et_routage_paytech_desactives(self):
        for nom in (
            "PAYTECH_ENABLED",
            "PAYTECH_OWNER_FLOW_ENABLED",
            "PAYTECH_PRODUCTION_CONFIRMED",
            "PAYTECH_IPN_ENABLED",
            "PAYTECH_TRAITEMENT_ENABLED",
            "PAYTECH_ATTRIBUTION_ENABLED",
        ):
            with self.subTest(reglage=nom):
                self.assertIs(getattr(profil, nom), False)

    def test_aucune_cle_chargee(self):
        for nom in (
            "PAYTECH_API_KEY",
            "PAYTECH_API_SECRET",
            "PAYDUNYA_MASTER_KEY",
            "PAYDUNYA_PRIVATE_KEY",
            "PAYDUNYA_TOKEN",
        ):
            with self.subTest(reglage=nom):
                self.assertEqual(getattr(profil, nom), "")

    def test_environnement_ne_peut_pas_activer_ce_profil(self):
        variables = {
            "PAYTECH_PROD_ENABLED": "True",
            "PAYTECH_PROD_OWNER_FLOW_ENABLED": "True",
            "PAYDUNYA_ENABLED": "True",
            "PAYDUNYA_LIVE_ENABLED": "True",
            "PAYDUNYA_LIVE_ATTRIBUTION_ENABLED": "True",
        }
        with patch.dict(os.environ, variables):
            valeurs = runpy.run_path(str(Path(profil.__file__)))
        for nom in (
            "PAYTECH_ENABLED",
            "PAYTECH_OWNER_FLOW_ENABLED",
            "PAYDUNYA_ENABLED",
            "PAYDUNYA_LIVE_ATTRIBUTION_ENABLED",
        ):
            with self.subTest(reglage=nom):
                self.assertIs(valeurs[nom], False)
