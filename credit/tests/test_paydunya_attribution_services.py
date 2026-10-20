"""Tests d'attribution sandbox sans reseau."""
from datetime import datetime, timedelta, timezone as datetime_timezone
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.test import TestCase, override_settings
from django.utils import timezone

from credit.abonnement_attribution_services import attribuer_periode_transaction_test
from credit.models import (
    Abonnement, NotificationAbonnement, OffreAbonnement, ParametresAbonnement,
    Proprietaire,
)
from credit.transaction_abonnement_services import preparer_transaction_abonnement


@override_settings(
    DEBUG=True, PAYDUNYA_MODE="test", PAYDUNYA_ENABLED=True,
    PAYDUNYA_TEST_ATTRIBUTION_ENABLED=True, TIME_ZONE="UTC", USE_TZ=True,
)
class AttributionAbonnementSandboxTests(TestCase):
    def setUp(self):
        reseau = patch(
            "httpx.Client", side_effect=AssertionError("Reseau interdit"))
        self.reseau = reseau.start()
        self.addCleanup(reseau.stop)
        utilisateur = get_user_model().objects.create_user(
            username="attribution_test", password=None)
        self.proprietaire = Proprietaire.objects.create(
            utilisateur=utilisateur, nom="Proprietaire TEST", email="attribution@example.com",
            email_verifie_le=timezone.now(),
        )
        self.parametres, _ = ParametresAbonnement.objects.update_or_create(
            pk=1, defaults={"renouvellement_anticipe_autorise": True},
        )
        self.offre = OffreAbonnement.objects.create(
            code="offre-attribution-test", nom="Mensuelle TEST", type_offre="mensuelle",
            prix=Decimal("1000"),
        )
        self.paiement, _ = preparer_transaction_abonnement(
            proprietaire_id=self.proprietaire.pk, offre_code=self.offre.code,
        )
        # Preuves simulees uniquement dans la base de test.
        self.paiement.statut = "payee"
        self.paiement.paiement_confirme_le = timezone.now()
        self.paiement.statut_prestataire = "completed"
        self.paiement.derniere_verification_reussie_le = timezone.now()
        self.paiement.dernier_code_prestataire = "00"
        self.paiement.montant_verifie = Decimal("1000")
        self.paiement.reference_prestataire = "test_attribution_simulee"
        self.paiement.full_clean()
        self.paiement.save()

    def tearDown(self):
        self.reseau.assert_not_called()

    def _attribuer(self):
        return attribuer_periode_transaction_test(
            proprietaire_id=self.proprietaire.pk, transaction_id=self.paiement.pk,
        )

    def test_attribution_lie_periode_et_notification(self):
        periode, cree = self._attribuer()
        self.assertTrue(cree)
        self.paiement.refresh_from_db()
        self.assertEqual(self.paiement.abonnement_id, periode.pk)
        self.assertIsNotNone(self.paiement.attribution_effectuee_le)
        self.assertEqual(periode.prix_applique, Decimal("1000"))
        self.assertEqual(periode.proprietaire_id, self.proprietaire.pk)
        self.assertEqual(NotificationAbonnement.objects.filter(
            transaction=self.paiement, type_notification="abonnement_attribue",
        ).count(), 1)

    def test_deux_appels_ne_creent_pas_deux_periodes(self):
        premier, _ = self._attribuer()
        dates = (premier.debut_le, premier.echeance_le, premier.fin_grace_le)
        second, cree = self._attribuer()
        self.assertFalse(cree)
        self.assertEqual(premier.pk, second.pk)
        self.assertEqual(
            dates, (second.debut_le, second.echeance_le, second.fin_grace_le))
        self.assertEqual(Abonnement.objects.filter(
            proprietaire=self.proprietaire).count(), 1)
        self.assertEqual(NotificationAbonnement.objects.filter(
            transaction=self.paiement, type_notification="abonnement_attribue",
        ).count(), 1)

    @override_settings(PAYDUNYA_TEST_ATTRIBUTION_ENABLED=False)
    def test_option_desactivee_refuse(self):
        with self.assertRaises(ImproperlyConfigured):
            self._attribuer()
        self.assertFalse(Abonnement.objects.exists())

    @override_settings(DEBUG=False)
    def test_debug_false_refuse(self):
        with self.assertRaises(ImproperlyConfigured):
            self._attribuer()
        self.assertFalse(Abonnement.objects.exists())

    def test_paiement_en_attente_refuse(self):
        self.paiement.statut = "en_attente"
        self.paiement.paiement_confirme_le = None
        self.paiement.save(update_fields=["statut", "paiement_confirme_le"])
        with self.assertRaises(ValidationError):
            self._attribuer()
        self.assertFalse(Abonnement.objects.exists())

    def test_montant_verifie_different_bloque_et_conserve_paiement(self):
        self.paiement.montant_verifie = Decimal("999")
        self.paiement.save(update_fields=["montant_verifie"])
        with self.assertRaises(ValidationError):
            self._attribuer()
        self.paiement.refresh_from_db()
        self.assertEqual(self.paiement.statut, "payee")
        self.assertTrue(self.paiement.a_verifier)
        self.assertIsNone(self.paiement.abonnement_id)
        self.assertFalse(Abonnement.objects.exists())

    def test_alerte_verification_bloque(self):
        self.paiement.a_verifier = True
        self.paiement.motif_verification = "Verification PayDunya : incoherence"
        self.paiement.save(update_fields=["a_verifier", "motif_verification"])
        with self.assertRaises(ValidationError):
            self._attribuer()
        self.paiement.refresh_from_db()
        self.assertEqual(self.paiement.motif_verification,
                         "Verification PayDunya : incoherence")
        self.assertFalse(Abonnement.objects.exists())

    def test_prix_catalogue_modifie_conditions_initiales_conservees(self):
        self.offre.prix = Decimal("2000")
        self.offre.nom = "Nouveau nom catalogue"
        self.offre.save(update_fields=["prix", "nom"])
        periode, _ = self._attribuer()
        self.assertEqual(periode.prix_applique, Decimal("1000"))
        self.assertEqual(periode.nom_offre_applique, "Mensuelle TEST")

    def test_periode_future_bloque_mais_paiement_reste_confirme(self):
        debut = timezone.now() + timedelta(days=5)
        Abonnement.objects.create(
            proprietaire=self.proprietaire, offre=self.offre,
            nom_offre_applique=self.offre.nom, type_offre_applique="mensuelle",
            prix_applique=self.offre.prix, debut_le=debut,
            echeance_le=debut + timedelta(days=30), fin_grace_le=debut + timedelta(days=33),
        )
        with self.assertRaises(ValidationError):
            self._attribuer()
        self.paiement.refresh_from_db()
        self.assertEqual(self.paiement.statut, "payee")
        self.assertTrue(self.paiement.a_verifier)
        self.assertEqual(Abonnement.objects.count(), 1)

    def test_renouvellement_commence_a_echeance_courante(self):
        maintenant = timezone.now()
        echeance = maintenant + timedelta(days=20)
        Abonnement.objects.create(
            proprietaire=self.proprietaire, offre=self.offre,
            nom_offre_applique=self.offre.nom, type_offre_applique="mensuelle",
            prix_applique=self.offre.prix,
            debut_le=maintenant - timedelta(days=10), echeance_le=echeance,
            fin_grace_le=echeance + timedelta(days=3),
        )
        periode, _ = self._attribuer()
        self.assertEqual(periode.debut_le, echeance)

    def test_mois_calendaire_ajuste_fin_janvier(self):
        debut = datetime(2026, 1, 31, 12, tzinfo=datetime_timezone.utc)
        with patch("credit.abonnement_attribution_services.timezone.now", return_value=debut):
            periode, _ = self._attribuer()
        self.assertEqual(periode.debut_le, debut)
        self.assertEqual(periode.echeance_le, datetime(
            2026, 2, 28, 12, tzinfo=datetime_timezone.utc))
        self.assertEqual(periode.fin_grace_le - periode.echeance_le,
                         timedelta(days=self.parametres.duree_grace_effective_jours))

    def test_autre_proprietaire_refuse(self):
        utilisateur = get_user_model().objects.create_user(
            username="autre_attribution", password=None)
        autre = Proprietaire.objects.create(
            utilisateur=utilisateur, nom="Autre", email="autre-attribution@example.com",
            email_verifie_le=timezone.now(),
        )
        with self.assertRaises(ValidationError):
            attribuer_periode_transaction_test(
                proprietaire_id=autre.pk, transaction_id=self.paiement.pk,
            )
        self.assertFalse(Abonnement.objects.exists())

    def test_compte_suspendu_bloque_attribution(self):
        self.proprietaire.actif = False
        self.proprietaire.save(update_fields=["actif"])
        with self.assertRaises(ValidationError):
            self._attribuer()
        self.paiement.refresh_from_db()
        self.assertEqual(self.paiement.statut, "payee")
        self.assertTrue(self.paiement.a_verifier)
        self.assertFalse(Abonnement.objects.exists())
