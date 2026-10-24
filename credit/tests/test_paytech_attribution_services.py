"""Attribution locale simulee. Aucun appel PayTech et aucune base diagnostic utilisee."""
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import transaction
from django.test import SimpleTestCase, TransactionTestCase, override_settings
from django.utils import timezone

from credit import paytech_attribution_services as services
from credit.models import (
    Abonnement, CommandeAbonnement, NotificationAbonnement, OffreAbonnement,
    ParametresAbonnement, Proprietaire, TransactionAbonnement,
)
from credit.paytech_services import lien_paiement
from credit.transaction_abonnement_services import preparer_transaction_abonnement

CONFIG = dict(
    PAYTECH_ENV="test", PAYTECH_ENABLED=False,
    PAYTECH_PRODUCTION_CONFIRMED=False, PAYDUNYA_ENABLED=False,
    PAYTECH_DIAGNOSTIC_ATTRIBUTION_ENABLED=True, DEBUG=False,
    ROOT_URLCONF="config.urls_paytech_diagnostic",
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
)
TOKEN = "token_factice_attribution"


@override_settings(**CONFIG)
class GardeAttributionPayTechTests(SimpleTestCase):
    def setUp(self):
        temporaire = TemporaryDirectory()
        self.addCleanup(temporaire.cleanup)
        self.racine = Path(temporaire.name)
        contexte = override_settings(BASE_DIR=self.racine)
        contexte.enable()
        self.addCleanup(contexte.disable)
        self.connexion = SimpleNamespace(
            vendor="sqlite", settings_dict={
                "ENGINE": "django.db.backends.sqlite3",
                "NAME": str(self.racine / "db_paytech_diagnostic.sqlite3"),
            },
        )
        p = patch.object(services, "connection", self.connexion)
        p.start()
        self.addCleanup(p.stop)

    def test_bon_profil_accepte(self):
        services._exiger_diagnostic_isole()

    @override_settings(PAYTECH_DIAGNOSTIC_ATTRIBUTION_ENABLED=False)
    def test_flag_absent_refuse(self):
        with self.assertRaises(ImproperlyConfigured):
            services._exiger_diagnostic_isole()

    @override_settings(PAYTECH_ENV="prod")
    def test_production_refusee(self):
        with self.assertRaises(ImproperlyConfigured):
            services._exiger_diagnostic_isole()

    @override_settings(DEBUG=True)
    def test_debug_true_refuse(self):
        with self.assertRaises(ImproperlyConfigured):
            services._exiger_diagnostic_isole()

    def test_base_ordinaire_refusee(self):
        self.connexion.settings_dict["NAME"] = str(self.racine / "db.sqlite3")
        with self.assertRaises(ImproperlyConfigured):
            services._exiger_diagnostic_isole()

    def test_autre_backend_refuse(self):
        self.connexion.vendor = "postgresql"
        with self.assertRaises(ImproperlyConfigured):
            services._exiger_diagnostic_isole()

    @override_settings(PAYTECH_ENABLED=True)
    def test_integration_active_refusee(self):
        with self.assertRaises(ImproperlyConfigured):
            services._exiger_diagnostic_isole()

    @override_settings(ROOT_URLCONF="config.urls")
    def test_routes_ordinaires_refusees(self):
        with self.assertRaises(ImproperlyConfigured):
            services._exiger_diagnostic_isole()


@override_settings(PAYTECH_ENV="test", PAYTECH_ENABLED=False, EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class AttributionPayTechTests(TransactionTestCase):
    def setUp(self):
        # Seule la garde de chemin est remplacee : la vraie base temporaire
        # du test runner ne doit jamais etre renommee en base diagnostic.
        p = patch.object(services, "_exiger_diagnostic_isole")
        p.start()
        self.addCleanup(p.stop)
        utilisateur = get_user_model().objects.create_user(username="attribution-paytech-test", password=None)
        self.proprietaire, _ = Proprietaire.objects.get_or_create(
            utilisateur=utilisateur, defaults={"nom": "Attribution PayTech"},
        )
        self.proprietaire.email = "attribution@example.com"
        self.proprietaire.email_verifie_le = timezone.now()
        self.proprietaire.actif = True
        self.proprietaire.save()
        self.parametres, _ = ParametresAbonnement.objects.get_or_create(pk=1)
        self.offre = OffreAbonnement.objects.create(
            code="attribution-paytech", nom="Mensuelle", type_offre="mensuelle", prix=Decimal("3000"),
        )
        self.paiement, _ = preparer_transaction_abonnement(
            proprietaire_id=self.proprietaire.pk, offre_code=self.offre.code, prestataire="paytech",
        )
        if self.paiement.commande_id is None:
            self.paiement.commande = CommandeAbonnement.objects.create(**{
                nom: getattr(self.paiement, nom) for nom in services.CHAMPS_COMMANDE
            })
        self.paiement.statut = "payee"
        self.paiement.reference_prestataire = TOKEN
        self.paiement.url_paiement = lien_paiement(TOKEN)
        self.paiement.paiement_confirme_le = timezone.now()
        self.paiement.derniere_verification_reussie_le = timezone.now()
        self.paiement.statut_prestataire = "completed"
        self.paiement.dernier_code_prestataire = "1"
        self.paiement.montant_verifie = self.paiement.montant
        self.paiement.save()

    def attribuer(self, paiement=None, proprietaire_id=None):
        return services.attribuer_periode_paytech_diagnostic(
            proprietaire_id=self.proprietaire.pk if proprietaire_id is None else proprietaire_id,
            transaction_id=(paiement or self.paiement).pk,
        )

    def periode(self, debut, echeance):
        return Abonnement.objects.create(
            proprietaire=self.proprietaire, offre=self.offre,
            nom_offre_applique=self.paiement.nom_offre_applique,
            type_offre_applique="mensuelle", prix_applique=Decimal("3000"),
            debut_le=debut, echeance_le=echeance,
            fin_grace_le=echeance + timedelta(days=self.parametres.duree_grace_effective_jours),
        )

    def test_creation_et_liaisons_commande_transaction(self):
        periode, creee = self.attribuer()
        self.assertTrue(creee)
        self.paiement.refresh_from_db()
        self.assertEqual(self.paiement.abonnement_id, periode.pk)
        self.assertEqual(self.paiement.commande.abonnement_id, periode.pk)
        self.assertEqual(self.paiement.statut, "payee")
        self.assertIsNotNone(self.paiement.attribution_effectuee_le)

    def test_repetition_ne_change_pas_dates(self):
        periode, _ = self.attribuer()
        dates = (periode.debut_le, periode.echeance_le, periode.fin_grace_le)
        seconde, creee = self.attribuer()
        self.assertFalse(creee)
        self.assertEqual(seconde.pk, periode.pk)
        self.assertEqual((seconde.debut_le, seconde.echeance_le, seconde.fin_grace_le), dates)
        self.assertEqual(Abonnement.objects.count(), 1)

    def test_notification_unique(self):
        self.attribuer()
        self.attribuer()
        self.assertEqual(NotificationAbonnement.objects.filter(
            transaction=self.paiement, type_notification="abonnement_attribue",
        ).count(), 1)

    def test_aucun_client_http(self):
        with patch("httpx.Client", side_effect=AssertionError("Reseau interdit")):
            self.attribuer()

    def test_paiement_non_confirme_refuse(self):
        self.paiement.statut = "en_attente"
        self.paiement.paiement_confirme_le = None
        self.paiement.save()
        with self.assertRaises(ValidationError):
            self.attribuer()
        self.assertEqual(Abonnement.objects.count(), 0)

    def test_code_paydunya_00_refuse(self):
        self.paiement.dernier_code_prestataire = "00"
        self.paiement.save()
        with self.assertRaises(ValidationError):
            self.attribuer()
        self.assertEqual(Abonnement.objects.count(), 0)

    def test_transaction_paydunya_refusee(self):
        self.paiement.prestataire = "paydunya"
        self.paiement.save(update_fields=["prestataire"])
        with self.assertRaises(ValidationError):
            self.attribuer()
        self.assertEqual(Abonnement.objects.count(), 0)

    def test_montant_non_correspondant_refuse(self):
        self.paiement.montant_verifie = Decimal("103")
        self.paiement.save()
        with self.assertRaises(ValidationError):
            self.attribuer()
        self.paiement.refresh_from_db()
        self.assertEqual(self.paiement.statut, "payee")
        self.assertTrue(self.paiement.a_verifier)
        self.assertEqual(Abonnement.objects.count(), 0)

    def test_alerte_externe_conservee(self):
        self.paiement.a_verifier = True
        self.paiement.motif_verification = "Examen manuel a conserver"
        self.paiement.save()
        with self.assertRaises(ValidationError):
            self.attribuer()
        self.paiement.refresh_from_db()
        self.assertEqual(self.paiement.motif_verification, "Examen manuel a conserver")

    def test_proprietaire_suspendu_conserve_paiement(self):
        self.proprietaire.actif = False
        self.proprietaire.save(update_fields=["actif"])
        with self.assertRaises(ValidationError):
            self.attribuer()
        self.paiement.refresh_from_db()
        self.assertEqual(self.paiement.statut, "payee")
        self.assertIsNone(self.paiement.abonnement_id)
        self.assertTrue(self.paiement.a_verifier)

    def test_autre_proprietaire_refuse(self):
        with self.assertRaises(ValidationError):
            self.attribuer(proprietaire_id=self.proprietaire.pk + 100000)
        self.paiement.refresh_from_db()
        self.assertFalse(self.paiement.a_verifier)
        self.assertEqual(Abonnement.objects.count(), 0)

    def test_deuxieme_paiement_meme_commande_sans_deuxieme_periode(self):
        self.attribuer()
        autre = TransactionAbonnement.objects.create(
            **{nom: getattr(self.paiement, nom) for nom in services.CHAMPS_COMMANDE},
            commande_id=self.paiement.commande_id, prestataire="paytech", statut="payee",
            reference_prestataire="second_token_factice", paiement_confirme_le=timezone.now(),
            derniere_verification_reussie_le=timezone.now(), statut_prestataire="completed",
            dernier_code_prestataire="1", montant_verifie=Decimal("3000"),
        )
        with self.assertRaises(ValidationError) as erreur:
            self.attribuer(autre)
        self.assertEqual(erreur.exception.code, "commande_deja_attribuee")
        autre.refresh_from_db()
        self.assertEqual(autre.statut, "payee")
        self.assertTrue(autre.a_verifier)
        self.assertIsNone(autre.abonnement_id)
        self.assertEqual(Abonnement.objects.count(), 1)

    def test_conditions_commande_differentes_refusees(self):
        CommandeAbonnement.objects.filter(pk=self.paiement.commande_id).update(montant=Decimal("4000"))
        with self.assertRaises(ValidationError):
            self.attribuer()
        self.assertEqual(Abonnement.objects.count(), 0)

    def test_tentative_historique_sans_commande(self):
        self.paiement.commande = None
        self.paiement.save(update_fields=["commande"])
        periode, creee = self.attribuer()
        self.assertTrue(creee)
        self.assertIsNotNone(periode.pk)

    def test_savepoint_annule_periode_si_notification_echoue(self):
        original = services._notifier
        def notifier(paiement, type_notification):
            if type_notification == "abonnement_attribue":
                raise ValidationError("Echec simule", code="notification_simulee")
            return original(paiement, type_notification)
        with patch.object(services, "_notifier", side_effect=notifier):
            with self.assertRaises(ValidationError):
                self.attribuer()
        self.paiement.refresh_from_db()
        self.assertEqual(self.paiement.statut, "payee")
        self.assertIsNone(self.paiement.abonnement_id)
        self.assertTrue(self.paiement.a_verifier)
        self.assertEqual(Abonnement.objects.count(), 0)
        self.assertIsNone(CommandeAbonnement.objects.get(pk=self.paiement.commande_id).abonnement_id)

    def test_reprise_apres_reactivation(self):
        self.proprietaire.actif = False
        self.proprietaire.save(update_fields=["actif"])
        with self.assertRaises(ValidationError):
            self.attribuer()
        self.proprietaire.actif = True
        self.proprietaire.save(update_fields=["actif"])
        periode, creee = self.attribuer()
        self.paiement.refresh_from_db()
        self.assertTrue(creee)
        self.assertFalse(self.paiement.a_verifier)
        self.assertEqual(self.paiement.motif_verification, "")
        self.assertIsNotNone(periode.pk)

    def test_renouvellement_commence_a_echeance(self):
        self.parametres.renouvellement_anticipe_autorise = True
        self.parametres.save()
        maintenant = timezone.now()
        courante = self.periode(maintenant - timedelta(days=20), maintenant + timedelta(days=10))
        periode, _ = self.attribuer()
        self.assertEqual(periode.debut_le, courante.echeance_le)

    def test_periode_future_bloque_nouvelle_attribution(self):
        maintenant = timezone.now()
        self.periode(maintenant + timedelta(days=2), maintenant + timedelta(days=32))
        with self.assertRaises(ValidationError):
            self.attribuer()
        self.assertEqual(Abonnement.objects.count(), 1)

    def test_transaction_appelante_refusee(self):
        with transaction.atomic():
            with self.assertRaises(ImproperlyConfigured):
                self.attribuer()
        self.assertEqual(Abonnement.objects.count(), 0)
