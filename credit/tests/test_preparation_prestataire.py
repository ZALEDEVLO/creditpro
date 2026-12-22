"""Preparation des prestataires sur la base de test, sans paiement reseau."""
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.test import TestCase, override_settings
from django.utils import timezone

from credit.models import (
    Abonnement, CommandeAbonnement, OffreAbonnement,
    ParametresAbonnement, Proprietaire, TransactionAbonnement,
)
from credit.transaction_abonnement_services import (
    choisir_moyen_paiement_abonnement,
    preparer_transaction_abonnement,
)


@override_settings(PAYDUNYA_MODE="test", PAYTECH_ENV="test")
class PreparationPrestataireTests(TestCase):
    def setUp(self):
        utilisateur = get_user_model().objects.create_user(
            username="test-preparation-prestataire",
            email="prestataire@example.com",
            password=None,
        )
        self.proprietaire, _ = Proprietaire.objects.get_or_create(
            utilisateur=utilisateur,
            defaults={"nom": "Test prestataire"},
        )
        self.proprietaire.email = "prestataire@example.com"
        self.proprietaire.email_verifie_le = timezone.now()
        self.proprietaire.actif = True
        self.proprietaire.save()
        ParametresAbonnement.objects.update_or_create(
            pk=1, defaults={"renouvellement_anticipe_autorise": True},
        )
        self.offre = OffreAbonnement.objects.create(
            code="mensuelle-prestataire", nom="Mensuelle",
            type_offre="mensuelle", prix=Decimal("3000"), active=True,
        )

    def preparer(self, **options):
        return preparer_transaction_abonnement(
            proprietaire_id=self.proprietaire.pk,
            offre_code=self.offre.code,
            **options,
        )

    def test_paytech_prepare_explicitement_sans_attribuer(self):
        periodes = Abonnement.objects.count()
        paiement, cree = self.preparer(prestataire="paytech")
        self.assertTrue(cree)
        self.assertEqual(paiement.prestataire, "paytech")
        self.assertEqual(paiement.environnement, "test")
        self.assertEqual(paiement.statut, "preparee")
        self.assertIsNone(paiement.reference_prestataire)
        self.assertIsNone(paiement.abonnement_id)
        self.assertEqual(Abonnement.objects.count(), periodes)
        self.assertEqual(paiement.commande.montant, Decimal("3000"))

    def test_paytech_repete_retourne_la_meme_tentative(self):
        premiere, _ = self.preparer(prestataire="paytech")
        seconde, cree = self.preparer(prestataire="paytech")
        self.assertFalse(cree)
        self.assertEqual(premiere.pk, seconde.pk)
        self.assertEqual(TransactionAbonnement.objects.count(), 1)
        self.assertEqual(CommandeAbonnement.objects.count(), 1)

    def test_ancien_appel_reste_paydunya(self):
        paiement, cree = self.preparer()
        self.assertTrue(cree)
        self.assertEqual(paiement.prestataire, "paydunya")

    @override_settings(PAYTECH_ENV="prod", PAYDUNYA_MODE="test")
    def test_environnement_paytech_independant_du_mode_paydunya(self):
        paiement, _ = self.preparer(prestataire="paytech")
        self.assertEqual(paiement.environnement, "production")

    def test_prestataire_inconnu_ne_cree_rien(self):
        with self.assertRaises(ValidationError) as erreur:
            self.preparer(prestataire="inconnu")
        self.assertEqual(erreur.exception.code, "prestataire_invalide")
        self.assertFalse(TransactionAbonnement.objects.exists())
        self.assertFalse(CommandeAbonnement.objects.exists())

    def test_prestataire_none_ne_devient_pas_un_defaut(self):
        with self.assertRaises(ValidationError) as erreur:
            self.preparer(prestataire=None)
        self.assertEqual(erreur.exception.code, "prestataire_invalide")
        self.assertFalse(TransactionAbonnement.objects.exists())

    @override_settings(PAYTECH_ENV="incorrect")
    def test_configuration_paytech_invalide_ne_cree_rien(self):
        with self.assertRaises(ImproperlyConfigured):
            self.preparer(prestataire="paytech")
        self.assertFalse(CommandeAbonnement.objects.exists())

    def test_environnement_explicitement_incompatible_refuse(self):
        with self.assertRaises(ImproperlyConfigured):
            self.preparer(prestataire="paytech", environnement="production")
        self.assertFalse(TransactionAbonnement.objects.exists())

    def test_ancienne_tentative_rattachee_ne_devient_pas_paytech(self):
        ancienne, _ = self.preparer()
        with self.assertRaises(ValidationError) as erreur:
            self.preparer(prestataire="paytech")
        self.assertEqual(erreur.exception.code, "prestataire_transaction_incompatible")
        ancienne.refresh_from_db()
        self.assertEqual(ancienne.prestataire, "paydunya")
        self.assertEqual(TransactionAbonnement.objects.count(), 1)
        self.assertEqual(CommandeAbonnement.objects.count(), 1)

    def test_ancienne_tentative_non_rattachee_ne_devient_pas_paytech(self):
        ancienne = TransactionAbonnement.objects.create(
            proprietaire=self.proprietaire, offre=self.offre,
            nom_offre_applique=self.offre.nom,
            type_offre_applique=self.offre.type_offre,
            montant=self.offre.prix, devise="XOF", environnement="test",
            prestataire="paydunya", statut="preparee",
            email_facturation=self.proprietaire.email,
        )
        with self.assertRaises(ValidationError) as erreur:
            self.preparer(prestataire="paytech")
        self.assertEqual(erreur.exception.code, "prestataire_transaction_incompatible")
        ancienne.refresh_from_db()
        self.assertIsNone(ancienne.commande_id)
        self.assertEqual(ancienne.prestataire, "paydunya")
        self.assertEqual(TransactionAbonnement.objects.count(), 1)
        self.assertFalse(CommandeAbonnement.objects.exists())

    def test_choix_paytech_explicite(self):
        paiement, _ = self.preparer(prestataire="paytech")
        resultat = choisir_moyen_paiement_abonnement(
            proprietaire_id=self.proprietaire.pk,
            transaction_id=paiement.pk,
            moyen_paiement="wave", prestataire="paytech",
        )
        self.assertEqual(resultat.moyen_paiement, "wave")
        self.assertEqual(resultat.prestataire, "paytech")

    def test_ancien_appel_ne_modifie_pas_une_tentative_paytech(self):
        paiement, _ = self.preparer(prestataire="paytech")
        with self.assertRaises(ValidationError) as erreur:
            choisir_moyen_paiement_abonnement(
                proprietaire_id=self.proprietaire.pk,
                transaction_id=paiement.pk,
                moyen_paiement="wave",
            )
        self.assertEqual(erreur.exception.code, "transaction_introuvable")
        paiement.refresh_from_db()
        self.assertEqual(paiement.moyen_paiement, "")
