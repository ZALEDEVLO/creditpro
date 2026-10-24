"""Profils PayTech simulés : aucun secret réel, aucun réseau ni SQL."""

import os
from pathlib import Path
import runpy
from unittest.mock import patch

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase


def charger(**environnement):
    """Charge les réglages de production avec un environnement simulé."""
    with patch.dict(os.environ, environnement, clear=True):
        return runpy.run_module(
            "config.paytech_reglages_production",
            run_name="_validation_paytech_production",
        )


def valeurs_actives(**changements):
    """Retourne une configuration fictive pour les tests uniquement."""
    donnees = {
        "PAYTECH_PROD_ENABLED": "true",
        "PAYTECH_PRODUCTION_CONFIRMED": "true",
        "PAYTECH_PROD_API_KEY": "cle-factice-production",
        "PAYTECH_PROD_API_SECRET": "secret-factice-production",
    }
    donnees.update(changements)
    return donnees


class ReglagesPayTechTests(SimpleTestCase):
    def test_production_desactivee_par_defaut(self):
        cfg = charger()

        self.assertFalse(cfg["PAYTECH_ENABLED"])
        self.assertFalse(cfg["PAYTECH_OWNER_FLOW_ENABLED"])
        self.assertFalse(cfg["PAYTECH_IPN_ENABLED"])
        self.assertFalse(cfg["PAYTECH_TRAITEMENT_ENABLED"])
        self.assertFalse(cfg["PAYTECH_ATTRIBUTION_ENABLED"])

    def test_environnement_production_fixe(self):
        cfg = charger(PAYTECH_ENV="test")

        self.assertEqual(cfg["PAYTECH_ENV"], "prod")

    def test_origine_production_fixe(self):
        cfg = charger(
            PAYTECH_PUBLIC_BASE_URL="https://invalide.example",
        )

        self.assertEqual(
            cfg["PAYTECH_PUBLIC_BASE_URL"],
            "https://www.creditprogestion.com",
        )

    def test_ancienne_variable_activation_ignoree(self):
        cfg = charger(PAYTECH_ENABLED="true")

        self.assertFalse(cfg["PAYTECH_ENABLED"])

    def test_cles_generiques_non_utilisees(self):
        cfg = charger(
            PAYTECH_API_KEY="test-a-ne-pas-utiliser",
            PAYTECH_API_SECRET="test-a-ne-pas-utiliser",
        )

        self.assertEqual(cfg["PAYTECH_API_KEY"], "")
        self.assertEqual(cfg["PAYTECH_API_SECRET"], "")

    def test_cles_production_distinctes(self):
        cfg = charger(
            PAYTECH_PROD_API_KEY="cle-factice",
            PAYTECH_PROD_API_SECRET="secret-factice",
        )

        self.assertEqual(cfg["PAYTECH_API_KEY"], "cle-factice")
        self.assertEqual(cfg["PAYTECH_API_SECRET"], "secret-factice")

    def test_paydunya_ne_peut_pas_etre_reactive(self):
        cfg = charger(
            PAYDUNYA_LIVE_ENABLED="true",
            PAYDUNYA_LIVE_ATTRIBUTION_ENABLED="true",
        )

        self.assertFalse(cfg["PAYDUNYA_ENABLED"])
        self.assertFalse(cfg["PAYDUNYA_LIVE_ATTRIBUTION_ENABLED"])
        self.assertEqual(cfg["PAYDUNYA_PRIVATE_KEY"], "")

    def test_facturation_non_activee_par_env(self):
        cfg = charger(
            FACTURATION_PREPARATION_ENABLED="true",
            FACTURATION_APERCU_ENABLED="true",
        )

        self.assertFalse(cfg["FACTURATION_PREPARATION_ENABLED"])
        self.assertFalse(cfg["FACTURATION_APERCU_ENABLED"])

    def test_activation_sans_confirmation_refusee(self):
        with self.assertRaises(ImproperlyConfigured):
            charger(
                **valeurs_actives(
                    PAYTECH_PRODUCTION_CONFIRMED="false",
                )
            )

    def test_activation_sans_identifiants_refusee(self):
        with self.assertRaises(ImproperlyConfigured):
            charger(
                PAYTECH_PROD_ENABLED="true",
                PAYTECH_PRODUCTION_CONFIRMED="true",
            )

    def test_identifiants_masques_refuses(self):
        with self.assertRaises(ImproperlyConfigured):
            charger(
                **valeurs_actives(
                    PAYTECH_PROD_API_SECRET="*****",
                )
            )

    def test_configuration_service_seul_valide(self):
        cfg = charger(**valeurs_actives())

        self.assertTrue(cfg["PAYTECH_ENABLED"])
        self.assertFalse(cfg["PAYTECH_OWNER_FLOW_ENABLED"])

    def test_parcours_sans_traitement_refuse(self):
        with self.assertRaises(ImproperlyConfigured):
            charger(
                **valeurs_actives(
                    PAYTECH_PROD_OWNER_FLOW_ENABLED="true",
                )
            )

    def test_parcours_complet_simule(self):
        cfg = charger(
            **valeurs_actives(
                PAYTECH_PROD_OWNER_FLOW_ENABLED="true",
                PAYTECH_PROD_IPN_ENABLED="true",
                PAYTECH_PROD_TRAITEMENT_ENABLED="true",
                PAYTECH_PROD_ATTRIBUTION_ENABLED="true",
            )
        )

        self.assertTrue(cfg["PAYTECH_OWNER_FLOW_ENABLED"])
        self.assertTrue(cfg["PAYTECH_ATTRIBUTION_ENABLED"])

    def test_booleen_invalide_refuse(self):
        with self.assertRaises(ImproperlyConfigured):
            charger(
                PAYTECH_PROD_ENABLED="peut-etre",
            )

    def test_profil_local_force_desactivation(self):
        chemin = (
            Path(__file__).resolve().parents[2]
            / "config"
            / "paytech_reglages_locaux.py"
        )

        with patch.dict(os.environ, valeurs_actives(), clear=True):
            cfg = runpy.run_path(str(chemin))

        self.assertEqual(cfg["PAYTECH_ENV"], "test")
        self.assertFalse(cfg["PAYTECH_ENABLED"])
        self.assertFalse(cfg["PAYTECH_OWNER_FLOW_ENABLED"])
        self.assertEqual(cfg["PAYTECH_API_KEY"], "")
