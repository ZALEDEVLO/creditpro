"""Reprise PayTech simulee, sans API reelle et sans attribution."""
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.test import TransactionTestCase, override_settings
from django.utils import timezone

from credit.models import (
    Abonnement, CommandeAbonnement, NotificationAbonnement,
    OffreAbonnement, ParametresAbonnement, Proprietaire, TransactionAbonnement,
)
from credit.paytech_services import lien_paiement
from credit.paytech_reprise_services import reprendre_transaction_abonnement_paytech
from credit.paytech_reprise_affichage import contexte_reprise_paytech
from credit.transaction_abonnement_services import preparer_transaction_abonnement
from credit.abonnement_reprise_services import reprendre_transaction_abonnement
from credit.abonnement_reprise_affichage import contexte_reprise


@override_settings(
    PAYTECH_ENABLED=True, PAYTECH_ENV="test", PAYTECH_PRODUCTION_CONFIRMED=False,
    PAYTECH_API_KEY="cle-factice-reprise", PAYTECH_API_SECRET="secret-factice-reprise",
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
)
class ReprisePayTechTests(TransactionTestCase):
    def setUp(self):
        utilisateur = get_user_model().objects.create_user(username="reprise-paytech-test", password=None)
        self.proprietaire, _ = Proprietaire.objects.get_or_create(
            utilisateur=utilisateur, defaults={"nom": "Reprise PayTech"},
        )
        self.proprietaire.email = "reprise@example.com"
        self.proprietaire.email_verifie_le = timezone.now()
        self.proprietaire.actif = True
        self.proprietaire.save()
        ParametresAbonnement.objects.get_or_create(pk=1)
        offre = OffreAbonnement.objects.create(
            code="reprise-paytech-test", nom="Mensuelle", type_offre="mensuelle", prix=Decimal("3000"),
        )
        self.paiement, _ = preparer_transaction_abonnement(
            proprietaire_id=self.proprietaire.pk, offre_code=offre.code, prestataire="paytech",
        )
        if self.paiement.commande_id is None:
            self.paiement.commande = CommandeAbonnement.objects.create(
                proprietaire=self.proprietaire, offre=offre, nom_offre_applique=offre.nom,
                type_offre_applique=offre.type_offre, montant=offre.prix, devise="XOF", environnement="test",
            )
            self.paiement.save(update_fields=["commande"])

    def reprendre(self, **arguments):
        return reprendre_transaction_abonnement_paytech(
            proprietaire_id=self.proprietaire.pk, transaction_id=self.paiement.pk, **arguments,
        )

    def attente(self):
        self.paiement.statut = "en_attente"
        self.paiement.reference_prestataire = "token_factice_reprise"
        self.paiement.url_paiement = lien_paiement(self.paiement.reference_prestataire)
        self.paiement.facture_creee_le = timezone.now()
        self.paiement.save()

    def nouvelle(self, **modifications):
        champs = (
            "proprietaire_id", "offre_id", "commande_id", "nom_offre_applique",
            "type_offre_applique", "montant", "devise", "environnement", "prestataire",
        )
        donnees = {nom: getattr(self.paiement, nom) for nom in champs}
        donnees.update(modifications)
        return TransactionAbonnement.objects.create(**donnees)

    def test_preparation_reutilisee(self):
        paiement, creee = self.reprendre()
        self.assertEqual(paiement.pk, self.paiement.pk)
        self.assertFalse(creee)
        self.assertEqual(TransactionAbonnement.objects.count(), 1)

    def test_facture_en_attente_reutilisee(self):
        self.attente()
        paiement, creee = self.reprendre()
        self.assertEqual(paiement.pk, self.paiement.pk)
        self.assertFalse(creee)

    def test_paiement_confirme_bloque(self):
        self.paiement.statut = "payee"
        self.paiement.paiement_confirme_le = timezone.now()
        self.paiement.save()
        with self.assertRaises(ValidationError) as erreur:
            self.reprendre()
        self.assertEqual(erreur.exception.code, "paiement_deja_confirme")

    def test_anomalie_bloque(self):
        self.paiement.a_verifier = True
        self.paiement.motif_verification = "Examen manuel"
        self.paiement.save()
        with self.assertRaises(ValidationError):
            self.reprendre()

    def test_risque_accepte_ne_contourne_pas_incertitude(self):
        self.paiement.statut = "creation_en_cours"
        self.paiement.creation_resultat_incertain = True
        self.paiement.save()
        with self.assertRaises(ValidationError):
            self.reprendre(risque_accepte=True)
        self.assertEqual(TransactionAbonnement.objects.count(), 1)

    def test_annulation_locale_non_suffisante(self):
        self.paiement.statut = "annulee"
        self.paiement.save()
        with self.assertRaises(ValidationError):
            self.reprendre()
        self.assertEqual(TransactionAbonnement.objects.count(), 1)

    def test_parcours_historique_refuse_paytech(self):
        with patch("credit.abonnement_reprise_services.exiger_paiement_active"), patch(
            "credit.abonnement_reprise_services.environnement_configure", return_value="test"
        ):
            with self.assertRaises(ValidationError):
                reprendre_transaction_abonnement(
                    proprietaire_id=self.proprietaire.pk, transaction_id=self.paiement.pk,
                )

    def test_dispatch_service_explicit(self):
        paiement, creee = reprendre_transaction_abonnement(
            proprietaire_id=self.proprietaire.pk, transaction_id=self.paiement.pk, prestataire="paytech",
        )
        self.assertEqual(paiement.pk, self.paiement.pk)
        self.assertFalse(creee)

    def test_dispatch_affichage_explicit(self):
        resultat = contexte_reprise(self.paiement, prestataire="paytech")
        self.assertEqual(resultat["code_reprise"], "preparation_existante")
        self.assertTrue(resultat["lancement_autorise"])

    def test_affichage_sans_ecriture(self):
        avant = [m.objects.count() for m in (TransactionAbonnement, CommandeAbonnement, Abonnement, NotificationAbonnement)]
        with patch("httpx.Client", side_effect=AssertionError("Reseau interdit")):
            contexte_reprise_paytech(self.paiement)
        apres = [m.objects.count() for m in (TransactionAbonnement, CommandeAbonnement, Abonnement, NotificationAbonnement)]
        self.assertEqual(avant, apres)

    def test_affichage_paiement_confirme(self):
        self.paiement.statut = "payee"
        self.paiement.paiement_confirme_le = timezone.now()
        self.paiement.save()
        resultat = contexte_reprise_paytech(self.paiement)
        self.assertTrue(resultat["commande_payee"])
        self.assertFalse(resultat["reprise_disponible"])
        self.assertFalse(resultat["lancement_autorise"])

    def test_autre_proprietaire_refuse(self):
        with self.assertRaises(ValidationError):
            reprendre_transaction_abonnement_paytech(
                proprietaire_id=self.proprietaire.pk + 100000, transaction_id=self.paiement.pk,
            )

    def test_autre_prestataire_refuse(self):
        self.paiement.prestataire = "paydunya"
        self.paiement.save(update_fields=["prestataire"])
        with self.assertRaises(ValidationError):
            self.reprendre()

    def test_historique_mixte_non_masque(self):
        self.nouvelle(prestataire="paydunya")
        resultat = contexte_reprise_paytech(self.paiement)
        self.assertEqual(len(resultat["tentatives_commande"]), 2)
        self.assertEqual(resultat["code_reprise"], "historique_prestataires_distincts")
        with self.assertRaises(ValidationError):
            self.reprendre()

    def test_ancienne_facture_bloque_preparation_suivante(self):
        self.attente()
        self.nouvelle()
        resultat = contexte_reprise_paytech(self.paiement)
        self.assertEqual(resultat["code_reprise"], "ancienne_tentative_a_rapprocher")
        self.assertFalse(resultat["reprise_disponible"])
        with self.assertRaises(ValidationError):
            self.reprendre(risque_accepte=True)

    def test_risque_non_booleen_refuse(self):
        with self.assertRaises(ValidationError) as erreur:
            self.reprendre(risque_accepte=1)
        self.assertEqual(erreur.exception.code, "acceptation_invalide")

    def test_aucun_client_http_pendant_reprise(self):
        with patch("httpx.Client", side_effect=AssertionError("Reseau interdit")):
            self.reprendre()

    def test_commande_incoherente_refusee(self):
        CommandeAbonnement.objects.filter(pk=self.paiement.commande_id).update(montant=Decimal("4000"))
        self.paiement.refresh_from_db()
        resultat = contexte_reprise_paytech(self.paiement)
        self.assertEqual(resultat["code_reprise"], "conditions_commande_incoherentes")
        with self.assertRaises(ValidationError):
            self.reprendre()

    @override_settings(PAYTECH_ENABLED=False)
    def test_integration_desactivee_refuse_action(self):
        with self.assertRaises(ImproperlyConfigured):
            self.reprendre()

    def test_tentative_recente_retrouvee_sans_creation(self):
        self.paiement.statut = "echouee"
        self.paiement.save()
        derniere = self.nouvelle()
        paiement, creee = self.reprendre()
        self.assertEqual(paiement.pk, derniere.pk)
        self.assertFalse(creee)
        self.assertEqual(TransactionAbonnement.objects.count(), 2)

    @override_settings(PAYTECH_ENV="invalide")
    def test_configuration_invalide_affichage_bloquant(self):
        resultat = contexte_reprise_paytech(self.paiement)
        self.assertTrue(resultat["reprise_bloquante"])
        self.assertFalse(resultat["reprise_disponible"])

    def test_historique_affichage_ancien_parcours_ne_presente_pas_paytech(self):
        resultat = contexte_reprise(self.paiement)
        self.assertFalse(resultat["tentative_courante"])
        self.assertFalse(resultat["reprise_disponible"])
