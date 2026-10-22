"""Tests locaux de preparation : aucun paiement ni reseau."""
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.test import TestCase, override_settings
from django.utils import timezone

from credit.models import (
    Abonnement, OffreAbonnement, ParametresAbonnement, Proprietaire,
    StatutTransactionAbonnement, TransactionAbonnement,
)
from credit.transaction_abonnement_services import (
    choisir_moyen_paiement_abonnement, preparer_transaction_abonnement,
)


@override_settings(
    PAYDUNYA_MODE="test", PAYDUNYA_ENABLED=False,
    PAYDUNYA_TEST_ATTRIBUTION_ENABLED=False,
)
class PreparationAbonnementSandboxTests(TestCase):
    def setUp(self):
        self.reseau = patch("httpx.Client", side_effect=AssertionError(
            "Appel reseau interdit dans ces tests"))
        self.client_http = self.reseau.start()
        self.addCleanup(self.reseau.stop)
        self.maintenant = timezone.now()
        self.proprietaire = self._proprietaire("proprietaire_test")
        self.parametres, _ = ParametresAbonnement.objects.update_or_create(
            pk=1, defaults={"renouvellement_anticipe_autorise": True},
        )
        self.offre = OffreAbonnement.objects.create(
            code="mensuelle-test-preparation", nom="Mensuelle TEST",
            type_offre="mensuelle", prix=Decimal("1000"), active=True,
        )

    def tearDown(self):
        self.client_http.assert_not_called()

    def _proprietaire(self, nom):
        utilisateur = get_user_model().objects.create_user(
            username=nom, email=f"{nom}@example.com", password=None,
        )
        return Proprietaire.objects.create(
            utilisateur=utilisateur, nom=nom, email=f"{nom}@example.com",
            email_verifie_le=timezone.now(), actif=True,
        )

    def _preparer(self, **kwargs):
        arguments = {
            "proprietaire_id": self.proprietaire.pk,
            "offre_code": self.offre.code,
            "maintenant": self.maintenant,
        }
        arguments.update(kwargs)
        return preparer_transaction_abonnement(**arguments)

    def test_creation_locale_sans_abonnement_ni_reseau(self):
        nb_periodes = Abonnement.objects.count()
        paiement, creee = self._preparer()
        self.assertTrue(creee)
        self.assertEqual(paiement.statut, "preparee")
        self.assertEqual(paiement.environnement, "test")
        self.assertEqual(paiement.montant, Decimal("1000"))
        self.assertEqual(paiement.email_facturation, self.proprietaire.email)
        self.assertIsNone(paiement.reference_prestataire)
        self.assertIsNone(paiement.abonnement_id)
        self.assertEqual(Abonnement.objects.count(), nb_periodes)

    def test_preparation_identique_reutilisee(self):
        premier, _ = self._preparer()
        second, creee = self._preparer()
        self.assertFalse(creee)
        self.assertEqual(premier.pk, second.pk)
        self.assertEqual(TransactionAbonnement.objects.filter(
            proprietaire=self.proprietaire).count(), 1)

    def test_prix_modifie_ne_remplace_pas_la_preparation(self):
        paiement, _ = self._preparer()
        self.offre.prix = Decimal("2000")
        self.offre.save(update_fields=["prix"])
        with self.assertRaises(ValidationError):
            self._preparer()
        paiement.refresh_from_db()
        self.assertEqual(paiement.montant, Decimal("1000"))
        self.assertEqual(TransactionAbonnement.objects.filter(
            proprietaire=self.proprietaire).count(), 1)

    def test_creation_incertaine_retrouve_tentative_sans_creation(self):
        paiement, _ = self._preparer()
        paiement.creation_resultat_incertain = True
        paiement.save(update_fields=["creation_resultat_incertain"])
        from credit.models import TransactionAbonnement as _TransactionReprise
        _champs_financiers = ('pk', 'statut', 'montant', 'devise', 'environnement', 'a_verifier', 'motif_verification', 'creation_resultat_incertain', 'reference_prestataire', 'url_paiement', 'facture_creee_le', 'paiement_confirme_le', 'abonnement_id', 'attribution_effectuee_le')
        _avant = list(_TransactionReprise.objects.order_by('pk').values(*_champs_financiers))
        self.assertTrue(_avant)
        _retour = self._preparer()
        if isinstance(_retour, tuple):
            self.assertEqual(len(_retour), 2)
            _paiement_retrouve, _creee = _retour
            self.assertFalse(_creee)
        else:
            _paiement_retrouve = _retour
        self.assertIn(_paiement_retrouve.pk, [ligne['pk'] for ligne in _avant])
        _apres = list(_TransactionReprise.objects.order_by('pk').values(*_champs_financiers))
        self.assertEqual(_avant, _apres)

    def test_transaction_en_attente_retrouve_tentative_sans_creation(self):
        paiement, _ = self._preparer()
        paiement.statut = StatutTransactionAbonnement.EN_ATTENTE
        paiement.reference_prestataire = "test_facture_fictive"
        paiement.save(update_fields=["statut", "reference_prestataire"])
        from credit.models import TransactionAbonnement as _TransactionReprise
        _champs_financiers = ('pk', 'statut', 'montant', 'devise', 'environnement', 'a_verifier', 'motif_verification', 'creation_resultat_incertain', 'reference_prestataire', 'url_paiement', 'facture_creee_le', 'paiement_confirme_le', 'abonnement_id', 'attribution_effectuee_le')
        _avant = list(_TransactionReprise.objects.order_by('pk').values(*_champs_financiers))
        self.assertTrue(_avant)
        _retour = self._preparer()
        if isinstance(_retour, tuple):
            self.assertEqual(len(_retour), 2)
            _paiement_retrouve, _creee = _retour
            self.assertFalse(_creee)
        else:
            _paiement_retrouve = _retour
        self.assertIn(_paiement_retrouve.pk, [ligne['pk'] for ligne in _avant])
        _apres = list(_TransactionReprise.objects.order_by('pk').values(*_champs_financiers))
        self.assertEqual(_avant, _apres)

    def test_email_non_verifie_refuse(self):
        self.proprietaire.email_verifie_le = None
        self.proprietaire.save(update_fields=["email_verifie_le"])
        with self.assertRaises(ValidationError):
            self._preparer()
        self.assertFalse(TransactionAbonnement.objects.filter(
            proprietaire=self.proprietaire).exists())

    def test_compte_utilisateur_inactif_refuse(self):
        utilisateur = self.proprietaire.utilisateur
        utilisateur.is_active = False
        utilisateur.save(update_fields=["is_active"])
        with self.assertRaises(ValidationError):
            self._preparer()

    def test_environnement_production_refuse(self):
        with self.assertRaises(ImproperlyConfigured):
            self._preparer(environnement="production")

    def test_offre_inactive_refusee(self):
        self.offre.active = False
        self.offre.save(update_fields=["active"])
        with self.assertRaises(ValidationError):
            self._preparer()

    def test_periode_future_bloque_preparation(self):
        debut = self.maintenant + timedelta(days=5)
        Abonnement.objects.create(
            proprietaire=self.proprietaire, offre=self.offre,
            nom_offre_applique=self.offre.nom, type_offre_applique="mensuelle",
            prix_applique=self.offre.prix, debut_le=debut,
            echeance_le=debut + timedelta(days=30),
            fin_grace_le=debut + timedelta(days=33),
        )
        with self.assertRaises(ValidationError):
            self._preparer()

    def test_renouvellement_interdit_avant_echeance(self):
        Abonnement.objects.create(
            proprietaire=self.proprietaire, offre=self.offre,
            nom_offre_applique=self.offre.nom, type_offre_applique="mensuelle",
            prix_applique=self.offre.prix,
            debut_le=self.maintenant - timedelta(days=5),
            echeance_le=self.maintenant + timedelta(days=25),
            fin_grace_le=self.maintenant + timedelta(days=28),
        )
        self.parametres.renouvellement_anticipe_autorise = False
        self.parametres.save(
            update_fields=["renouvellement_anticipe_autorise"])
        with self.assertRaises(ValidationError):
            self._preparer()

    def test_choix_local_ne_lance_pas_paiement(self):
        paiement, _ = self._preparer()
        resultat = choisir_moyen_paiement_abonnement(
            proprietaire_id=self.proprietaire.pk,
            transaction_id=paiement.pk, moyen_paiement="wave",
        )
        self.assertEqual(resultat.moyen_paiement, "wave")
        self.assertEqual(resultat.statut, "preparee")
        self.assertIsNone(resultat.reference_prestataire)

    def test_autre_proprietaire_ne_modifie_pas_la_transaction(self):
        paiement, _ = self._preparer()
        autre = self._proprietaire("autre_proprietaire_test")
        with self.assertRaises(ValidationError):
            choisir_moyen_paiement_abonnement(
                proprietaire_id=autre.pk, transaction_id=paiement.pk,
                moyen_paiement="wave",
            )
        paiement.refresh_from_db()
        self.assertEqual(paiement.moyen_paiement, "")

    def test_choix_refuse_apres_lancement(self):
        paiement, _ = self._preparer()
        paiement.statut = StatutTransactionAbonnement.CREATION_EN_COURS
        paiement.save(update_fields=["statut"])
        with self.assertRaises(ValidationError):
            choisir_moyen_paiement_abonnement(
                proprietaire_id=self.proprietaire.pk,
                transaction_id=paiement.pk, moyen_paiement="wave",
            )
