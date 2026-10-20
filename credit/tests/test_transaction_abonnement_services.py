"""Contrat actuel : preparation et preference locales, sans reseau.

PAYDUNYA_ENABLED=False bloque les actions reseau via les vues,
mais n'interdit pas ces deux services locaux en mode test.
Les utilitaires de compte et de dates restent couverts.
"""
import uuid
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import transaction
from django.test import TestCase, override_settings
from django.utils import timezone
from credit.abonnement_services import calculer_dates_abonnement
from credit.models import (
    Abonnement, EnvironnementPaiementAbonnement, MoyenPaiementAbonnement,
    OffreAbonnement, ParametresAbonnement, Proprietaire, TransactionAbonnement,
)
from credit.transaction_abonnement_services import (
    _determiner_debut_propose, _verrouiller_proprietaire_autorise,
    choisir_moyen_paiement_abonnement, preparer_transaction_abonnement,
)


class FixturesTransactions:
    def setUp(self):
        super().setUp()
        self.maintenant = timezone.now()
        User = get_user_model()
        identifiant = User.USERNAME_FIELD
        donnees = {identifiant: "abonnement-test@example.com", "password": None}
        if identifiant != "email":
            donnees["email"] = "abonnement-test@example.com"
        self.utilisateur = User.objects.create_user(**donnees)
        self.proprietaire = Proprietaire.objects.create(
            utilisateur=self.utilisateur, nom="Propriétaire test abonnement",
            email="abonnement-test@example.com", email_verifie_le=self.maintenant, actif=True,
        )
        self.parametres, _ = ParametresAbonnement.objects.update_or_create(pk=1, defaults={
            "essai_active": True, "duree_essai_jours": 30, "duree_grace_jours": 3,
            "seuil_expiration_jours": 7, "renouvellement_anticipe_autorise": True,
        })
        self.mensuelle = OffreAbonnement.objects.create(
            code="test-utilitaires-mensuel", nom="Mensuelle test", type_offre="mensuelle",
            prix=Decimal("3000"), active=True,
        )
        for cible in ("httpx.Client", "requests.sessions.Session.request"):
            garde = patch(cible, side_effect=AssertionError(
                "Reseau interdit pour les services locaux"))
            mock = garde.start()
            self.addCleanup(garde.stop)
            self.addCleanup(mock.assert_not_called)

    def _preparer(self, **options):
        valeurs = {"proprietaire_id": self.proprietaire.pk,
                   "offre_code": self.mensuelle.code, "maintenant": self.maintenant}
        valeurs.update(options)
        return preparer_transaction_abonnement(**valeurs)

    def _etat(self):
        return [list(m.objects.order_by("pk").values()) for m in (
            Proprietaire, OffreAbonnement, ParametresAbonnement, TransactionAbonnement, Abonnement,
        )]


@override_settings(PAYDUNYA_MODE="test", PAYDUNYA_ENABLED=False,
                   PAYDUNYA_TEST_ATTRIBUTION_ENABLED=False)
class TransactionsAbonnementLocalesTests(FixturesTransactions, TestCase):
    def test_preparation_locale_sans_integration_ni_abonnement(self):
        paiement, creee = self._preparer()
        self.assertTrue(creee)
        self.assertEqual(paiement.proprietaire_id, self.proprietaire.pk)
        self.assertEqual(paiement.statut, "preparee")
        self.assertEqual(paiement.montant, Decimal("3000"))
        self.assertIsNone(paiement.reference_prestataire)
        self.assertFalse(paiement.url_paiement)
        self.assertIsNone(paiement.abonnement_id)
        self.assertEqual(TransactionAbonnement.objects.count(), 1)
        self.assertFalse(Abonnement.objects.exists())

    def test_preparation_identique_reutilisee(self):
        paiement, _ = self._preparer()
        avant = self._etat()
        seconde, creee = self._preparer()
        self.assertFalse(creee)
        self.assertEqual(paiement.pk, seconde.pk)
        self.assertEqual(self._etat(), avant)

    def test_environnements_non_test_refuses_sans_mutation(self):
        avant = self._etat()
        for env in (EnvironnementPaiementAbonnement.PRODUCTION, "inconnu", None):
            with self.subTest(environnement=env):
                with self.assertRaises(ImproperlyConfigured):
                    self._preparer(environnement=env)
                self.assertEqual(self._etat(), avant)
        with self.settings(PAYDUNYA_MODE="live"):
            with self.assertRaises(ImproperlyConfigured):
                self._preparer()
        self.assertEqual(self._etat(), avant)

    def test_parametres_invalides_refuses_sans_mutation(self):
        avant = self._etat()
        for options in ({"offre_code": None}, {"offre_code": ""},
                        {"offre_code": "absente"}, {"maintenant": "date-invalide"}):
            with self.subTest(options=options):
                with self.assertRaises(ValidationError):
                    self._preparer(**options)
                self.assertEqual(self._etat(), avant)

    def test_choix_local_facultatif_sans_facture_ni_periode(self):
        paiement, _ = self._preparer()
        for moyen in (MoyenPaiementAbonnement.WAVE, MoyenPaiementAbonnement.ORANGE_MONEY, ""):
            with self.subTest(moyen=moyen):
                resultat = choisir_moyen_paiement_abonnement(
                    proprietaire_id=self.proprietaire.pk, transaction_id=paiement.pk,
                    moyen_paiement=moyen,
                )
                resultat.refresh_from_db()
                self.assertEqual(resultat.moyen_paiement, moyen)
                self.assertEqual(resultat.statut, "preparee")
                self.assertIsNone(resultat.reference_prestataire)
                self.assertFalse(resultat.url_paiement)
                self.assertIsNone(resultat.abonnement_id)
                self.assertEqual(TransactionAbonnement.objects.count(), 1)
                self.assertFalse(Abonnement.objects.exists())

    def test_choix_invalide_ou_transaction_absente_sans_mutation(self):
        paiement, _ = self._preparer()
        avant = self._etat()
        for moyen in ("moyen-fictif", None, 123):
            with self.subTest(moyen=moyen):
                with self.assertRaises(ValidationError):
                    choisir_moyen_paiement_abonnement(
                        proprietaire_id=self.proprietaire.pk,
                        transaction_id=paiement.pk, moyen_paiement=moyen,
                    )
                self.assertEqual(self._etat(), avant)
        with self.assertRaises(ValidationError):
            choisir_moyen_paiement_abonnement(proprietaire_id=self.proprietaire.pk,
                                              transaction_id=uuid.uuid4(), moyen_paiement="")
        self.assertEqual(self._etat(), avant)


class UtilitairesTransactionAbonnementTests(FixturesTransactions, TestCase):
    def creer_periode(self, *, debut_le):
        echeance, grace = calculer_dates_abonnement(self.mensuelle.type_offre, debut_le,
                                                    parametres=self.parametres)
        periode = Abonnement(
            proprietaire=self.proprietaire, offre=self.mensuelle,
            nom_offre_applique=self.mensuelle.nom, type_offre_applique=self.mensuelle.type_offre,
            prix_applique=self.mensuelle.prix, debut_le=debut_le,
            echeance_le=echeance, fin_grace_le=grace,
        )
        periode.full_clean()
        periode.save()
        return periode

    def determiner_debut(self):
        return _determiner_debut_propose(self.proprietaire, maintenant=self.maintenant,
                                         parametres=self.parametres)

    def verifier_compte(self):
        with transaction.atomic():
            return _verrouiller_proprietaire_autorise(self.proprietaire.pk)

    def _refus_compte(self):
        with self.assertRaises(ValidationError) as erreur:
            self.verifier_compte()
        self.assertEqual(erreur.exception.code, "proprietaire_non_autorise")

    def test_proprietaire_autorise_accepte(self):
        self.assertEqual(self.verifier_compte().pk, self.proprietaire.pk)

    def test_proprietaire_inactif_refuse(self):
        self.proprietaire.actif = False
        self.proprietaire.save(update_fields=["actif"])
        self._refus_compte()

    def test_email_non_verifie_refuse(self):
        self.proprietaire.email_verifie_le = None
        self.proprietaire.save(update_fields=["email_verifie_le"])
        self._refus_compte()

    def test_utilisateur_inactif_refuse(self):
        self.utilisateur.is_active = False
        self.utilisateur.save(update_fields=["is_active"])
        self._refus_compte()

    def test_utilisateur_staff_refuse(self):
        self.utilisateur.is_staff = True
        self.utilisateur.save(update_fields=["is_staff"])
        self._refus_compte()

    def test_utilisateur_superuser_refuse(self):
        self.utilisateur.is_superuser = True
        self.utilisateur.save(update_fields=["is_superuser"])
        self._refus_compte()

    def test_sans_periode_debut_propose_maintenant(self):
        avant = self._etat()
        self.assertEqual(self.determiner_debut(), self.maintenant)
        self.assertEqual(self._etat(), avant)

    def test_renouvellement_anticipe_propose_echeance(self):
        periode = self.creer_periode(
            debut_le=self.maintenant - timedelta(days=5))
        avant = self._etat()
        self.assertEqual(self.determiner_debut(), periode.echeance_le)
        self.assertEqual(self._etat(), avant)

    def test_renouvellement_anticipe_interdit(self):
        self.creer_periode(debut_le=self.maintenant - timedelta(days=5))
        self.parametres.renouvellement_anticipe_autorise = False
        self.parametres.save(
            update_fields=["renouvellement_anticipe_autorise"])
        with self.assertRaises(ValidationError) as erreur:
            self.determiner_debut()
        self.assertEqual(erreur.exception.code,
                         "renouvellement_anticipe_interdit")

    def test_periode_future_refuse_nouvelle_proposition(self):
        self.creer_periode(debut_le=self.maintenant + timedelta(days=5))
        with self.assertRaises(ValidationError) as erreur:
            self.determiner_debut()
        self.assertEqual(erreur.exception.code, "periode_future_existante")

    def test_grace_propose_debut_maintenant_sans_modification(self):
        periode = self.creer_periode(
            debut_le=self.maintenant - timedelta(days=10))
        echeance = self.maintenant - timedelta(days=1)
        grace = self.maintenant + timedelta(days=2)
        Abonnement.objects.filter(pk=periode.pk).update(
            echeance_le=echeance, fin_grace_le=grace)
        avant = self._etat()
        self.assertEqual(self.determiner_debut(), self.maintenant)
        periode.refresh_from_db()
        self.assertEqual(periode.echeance_le, echeance)
        self.assertEqual(periode.fin_grace_le, grace)
        self.assertEqual(self._etat(), avant)

    def test_periodes_concurrentes_refusent_proposition(self):
        for jours in (5, 3):
            debut = self.maintenant - timedelta(days=jours)
            echeance, grace = calculer_dates_abonnement(self.mensuelle.type_offre, debut,
                                                        parametres=self.parametres)
            Abonnement.objects.create(
                proprietaire=self.proprietaire, offre=self.mensuelle,
                nom_offre_applique=self.mensuelle.nom, type_offre_applique=self.mensuelle.type_offre,
                prix_applique=self.mensuelle.prix, debut_le=debut,
                echeance_le=echeance, fin_grace_le=grace,
            )
        with self.assertRaises(ValidationError) as erreur:
            self.determiner_debut()
        self.assertEqual(erreur.exception.code, "periodes_concurrentes")
