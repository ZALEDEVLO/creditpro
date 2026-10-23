"""Orchestration PayTech sur base de test avec API simulee."""
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import connection, transaction
from django.test import TransactionTestCase, override_settings
from django.utils import timezone

from credit import paytech_lancement_services as services
from credit.models import (
    Abonnement, NotificationAbonnement, OffreAbonnement,
    ParametresAbonnement, Proprietaire, TransactionAbonnement,
)
from credit.paytech_services import ErreurPayTech, lien_paiement
from credit.transaction_abonnement_services import preparer_transaction_abonnement


@override_settings(
    PAYTECH_ENABLED=True, PAYTECH_ENV="test", PAYTECH_PRODUCTION_CONFIRMED=False,
    PAYTECH_API_KEY="cle-factice", PAYTECH_API_SECRET="secret-factice",
    PAYTECH_PUBLIC_BASE_URL="https://creditpro.example",
)
class LancementPayTechTests(TransactionTestCase):
    def setUp(self):
        utilisateur = get_user_model().objects.create_user(
            username="test-lancement-paytech", password=None,
        )
        self.proprietaire, _ = Proprietaire.objects.get_or_create(
            utilisateur=utilisateur, defaults={"nom": "Test lancement"},
        )
        self.proprietaire.email = "lancement@example.com"
        self.proprietaire.email_verifie_le = timezone.now()
        self.proprietaire.actif = True
        self.proprietaire.save()
        ParametresAbonnement.objects.update_or_create(
            pk=1, defaults={"renouvellement_anticipe_autorise": True},
        )
        self.offre = OffreAbonnement.objects.create(
            code="mensuelle-lancement-paytech", nom="Mensuelle",
            type_offre="mensuelle", prix=Decimal("3000"), active=True,
        )
        self.paiement, _ = preparer_transaction_abonnement(
            proprietaire_id=self.proprietaire.pk,
            offre_code=self.offre.code, prestataire="paytech",
        )
        self.arguments = {
            "proprietaire_id": self.proprietaire.pk,
            "transaction_id": self.paiement.pk,
            "ipn_url": "https://creditpro.example/paiements/paytech/ipn/",
            "success_url": "https://creditpro.example/paiements/paytech/retour/",
            "cancel_url": "https://creditpro.example/paiements/paytech/annulation/",
        }
        self.token = "token_factice_orchestration"
        self.resultat = {
            "token": self.token,
            "url_paiement": lien_paiement(self.token), "success": 1,
        }
        p = patch.object(services, "creer_demande_paiement", return_value=self.resultat)
        self.api = p.start()
        self.addCleanup(p.stop)

    def lancer(self, **options):
        return services.lancer_paiement_abonnement_paytech(**(self.arguments | options))

    def rafraichir(self):
        self.paiement.refresh_from_db()
        return self.paiement

    def autre_tentative(self, **options):
        valeurs = {
            "commande": self.paiement.commande,
            "proprietaire": self.proprietaire,
            "offre": self.offre,
            "nom_offre_applique": self.offre.nom,
            "type_offre_applique": self.offre.type_offre,
            "montant": self.offre.prix, "devise": "XOF",
            "environnement": "test", "prestataire": "paytech",
            "email_facturation": self.proprietaire.email,
        }
        return TransactionAbonnement.objects.create(**(valeurs | options))

    def test_reservation_commise_avant_api_hors_transaction(self):
        def repondre(**donnees):
            self.assertFalse(connection.in_atomic_block)
            self.assertTrue(connection.get_autocommit())
            self.assertEqual(self.rafraichir().statut, "creation_en_cours")
            self.assertEqual(donnees["montant"], Decimal("3000"))
            return self.resultat
        self.api.side_effect = repondre
        paiement, existante = self.lancer()
        self.assertFalse(existante)
        self.assertEqual(paiement.statut, "en_attente")
        self.assertEqual(paiement.reference_prestataire, self.token)
        self.assertEqual(paiement.dernier_code_prestataire, "1")
        self.assertIsNotNone(paiement.facture_creee_le)
        self.api.assert_called_once()

    def test_creation_ne_confirme_et_n_attribue_pas(self):
        periodes = Abonnement.objects.count()
        notifications = NotificationAbonnement.objects.count()
        paiement, _ = self.lancer()
        self.assertIsNone(paiement.paiement_confirme_le)
        self.assertIsNone(paiement.abonnement_id)
        self.assertEqual(Abonnement.objects.count(), periodes)
        self.assertEqual(NotificationAbonnement.objects.count(), notifications)

    def test_deuxieme_appel_reutilise_facture_sans_api(self):
        premier, _ = self.lancer()
        second, existante = self.lancer()
        self.assertTrue(existante)
        self.assertEqual(premier.pk, second.pk)
        self.api.assert_called_once()

    def test_appel_reentrant_bloque_apres_reservation(self):
        def repondre(**donnees):
            with self.assertRaises(ValidationError) as erreur:
                self.lancer()
            self.assertEqual(erreur.exception.code, "lancement_non_autorise")
            return self.resultat
        self.api.side_effect = repondre
        self.lancer()
        self.api.assert_called_once()

    def test_erreur_conserve_incertain_et_interdit_relance(self):
        self.api.side_effect = ErreurPayTech(
            "reponse_non_acceptee", http_prestataire=200, succes_prestataire=-1,
        )
        with self.assertRaises(ErreurPayTech):
            self.lancer()
        paiement = self.rafraichir()
        self.assertEqual(paiement.statut, "creation_en_cours")
        self.assertTrue(paiement.a_verifier)
        self.assertTrue(paiement.creation_resultat_incertain)
        self.assertIn("HTTP=200 ; success=-1", paiement.motif_verification)
        self.assertIsNone(paiement.reference_prestataire)
        with self.assertRaises(ValidationError):
            self.lancer()
        self.api.assert_called_once()

    def test_token_recupere_sur_erreur_conserve_sans_lien(self):
        self.api.side_effect = ErreurPayTech(
            "lien_creation_inattendu", token_recupere=self.token,
        )
        with self.assertRaises(ErreurPayTech):
            self.lancer()
        paiement = self.rafraichir()
        self.assertEqual(paiement.reference_prestataire, self.token)
        self.assertEqual(paiement.url_paiement, "")
        self.assertTrue(paiement.creation_resultat_incertain)

    def test_exception_interne_ne_revele_pas_le_message(self):
        self.api.side_effect = RuntimeError("SECRET_A_NE_PAS_EXPOSER")
        with self.assertRaises(ErreurPayTech) as erreur:
            self.lancer()
        self.assertEqual(erreur.exception.code, "erreur_creation_interne")
        self.assertNotIn("SECRET", str(erreur.exception))
        self.assertNotIn("SECRET", self.rafraichir().motif_verification)

    def test_resultat_malforme_reste_incertain(self):
        self.api.return_value = {}
        with self.assertRaises(ErreurPayTech):
            self.lancer()
        self.assertTrue(self.rafraichir().creation_resultat_incertain)

    @override_settings(PAYTECH_ENABLED=False)
    def test_desactivation_ne_reserve_pas(self):
        with self.assertRaises(ImproperlyConfigured):
            self.lancer()
        self.assertEqual(self.rafraichir().statut, "preparee")
        self.api.assert_not_called()

    def test_appel_dans_atomic_refuse(self):
        with transaction.atomic():
            with self.assertRaises(ImproperlyConfigured):
                self.lancer()
        self.assertEqual(self.rafraichir().statut, "preparee")
        self.api.assert_not_called()

    def test_tentative_paydunya_refusee(self):
        self.paiement.prestataire = "paydunya"
        self.paiement.save(update_fields=["prestataire"])
        with self.assertRaises(ValidationError) as erreur:
            self.lancer()
        self.assertEqual(erreur.exception.code, "transaction_introuvable")
        self.assertEqual(self.rafraichir().statut, "preparee")
        self.api.assert_not_called()

    def test_proprietaire_suspendu_refuse(self):
        self.proprietaire.actif = False
        self.proprietaire.save(update_fields=["actif"])
        with self.assertRaises(ValidationError):
            self.lancer()
        self.assertEqual(self.rafraichir().statut, "preparee")
        self.api.assert_not_called()

    def test_url_externe_refusee_avant_reservation(self):
        with self.assertRaises(ImproperlyConfigured):
            self.lancer(ipn_url="https://autre.example/ipn/")
        self.assertEqual(self.rafraichir().statut, "preparee")
        self.api.assert_not_called()

    def test_autre_creation_en_cours_bloque(self):
        self.autre_tentative(statut="creation_en_cours")
        with self.assertRaises(ValidationError) as erreur:
            self.lancer()
        self.assertEqual(erreur.exception.code, "autre_tentative_a_verifier")
        self.assertEqual(self.rafraichir().statut, "preparee")
        self.api.assert_not_called()

    def test_paiement_confirme_de_la_commande_bloque(self):
        self.autre_tentative(statut="payee", paiement_confirme_le=timezone.now())
        with self.assertRaises(ValidationError) as erreur:
            self.lancer()
        self.assertEqual(erreur.exception.code, "paiement_deja_confirme")
        self.api.assert_not_called()

    def test_suspension_pendant_api_ne_perd_pas_facture(self):
        def repondre(**donnees):
            Proprietaire.objects.filter(pk=self.proprietaire.pk).update(actif=False)
            return self.resultat
        self.api.side_effect = repondre
        paiement, _ = self.lancer()
        self.assertEqual(paiement.statut, "en_attente")
        self.assertEqual(paiement.reference_prestataire, self.token)

    def test_facture_existante_incoherente_ne_relance_pas(self):
        self.lancer()
        TransactionAbonnement.objects.filter(pk=self.paiement.pk).update(
            url_paiement="https://autre.example/checkout",
        )
        with self.assertRaises(ValidationError) as erreur:
            self.lancer()
        self.assertEqual(erreur.exception.code, "facture_a_verifier")
        self.api.assert_called_once()

    def test_paiement_confirme_pendant_api_non_retrograde(self):
        def repondre(**donnees):
            # Simulation d'une confirmation serveur concurrente, pas une API publique.
            TransactionAbonnement.objects.filter(pk=self.paiement.pk).update(
                statut="payee", paiement_confirme_le=timezone.now(),
                reference_prestataire=self.token,
            )
            return self.resultat
        self.api.side_effect = repondre
        paiement, existante = self.lancer()
        self.assertTrue(existante)
        self.assertEqual(paiement.statut, "payee")
        self.assertIsNotNone(paiement.paiement_confirme_le)
        self.api.assert_called_once()
