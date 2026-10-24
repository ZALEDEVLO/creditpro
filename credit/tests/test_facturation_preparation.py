"""Brouillons de facturation simules : aucun PDF, mail ou API reelle."""
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail, serializers
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import transaction
from django.test import TransactionTestCase, override_settings
from django.utils import timezone

from credit.models import (
    Abonnement, CommandeAbonnement, DossierFacturationAbonnement,
    OffreAbonnement, ParametresAbonnement, Proprietaire, TransactionAbonnement,
)
from credit.facturation_preparation_services import preparer_dossier_facturation
from credit.transaction_abonnement_services import preparer_transaction_abonnement


@override_settings(FACTURATION_PREPARATION_ENABLED=True, PAYTECH_ENV="prod", PAYTECH_ENABLED=False, EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class PreparationDossierFacturationTests(TransactionTestCase):
    def setUp(self):
        utilisateur = get_user_model().objects.create_user(username="dossier-facturation-test", password=None)
        self.proprietaire, _ = Proprietaire.objects.get_or_create(utilisateur=utilisateur, defaults={"nom": "Destinataire fictif"})
        self.proprietaire.email = "facturation@example.com"
        self.proprietaire.email_verifie_le = timezone.now()
        self.proprietaire.save()
        ParametresAbonnement.objects.get_or_create(pk=1)
        self.offre = OffreAbonnement.objects.create(code="dossier-facturation-test", nom="Mensuelle", type_offre="mensuelle", prix=Decimal("3000"))
        self.paiement, _ = preparer_transaction_abonnement(proprietaire_id=self.proprietaire.pk, offre_code=self.offre.code, prestataire="paytech", environnement="production")
        maintenant = timezone.now()
        self.periode = Abonnement.objects.create(
            proprietaire=self.proprietaire, offre=self.offre,
            nom_offre_applique=self.paiement.nom_offre_applique, type_offre_applique="mensuelle",
            prix_applique=Decimal("3000"), debut_le=maintenant,
            echeance_le=maintenant + timedelta(days=30), fin_grace_le=maintenant + timedelta(days=33),
        )
        self.paiement.statut = "payee"
        self.paiement.paiement_confirme_le = maintenant
        self.paiement.reference_prestataire = "token_factice_dossier_ne_pas_copier"
        self.paiement.statut_prestataire = "completed"
        self.paiement.dernier_code_prestataire = "1"
        self.paiement.montant_verifie = Decimal("3000")
        self.paiement.derniere_verification_reussie_le = maintenant
        self.paiement.abonnement = self.periode
        self.paiement.attribution_effectuee_le = maintenant
        self.paiement.email_facturation = self.proprietaire.email
        self.paiement.save()
        commande = self.paiement.commande
        commande.abonnement = self.periode
        commande.save(update_fields=["abonnement"])

    def preparer(self):
        return preparer_dossier_facturation(proprietaire_id=self.proprietaire.pk, transaction_id=self.paiement.pk)

    def test_creation_brouillon_sans_emission(self):
        dossier, cree = self.preparer()
        self.assertTrue(cree)
        self.assertEqual(dossier.etat, "a_completer")
        self.assertEqual(dossier.emetteur, {})
        self.assertEqual(dossier.montant_commande, Decimal("3000"))
        self.assertFalse(hasattr(dossier, "numero_facture"))

    def test_repetition_meme_dossier(self):
        premier, _ = self.preparer()
        second, cree = self.preparer()
        self.assertFalse(cree)
        self.assertEqual(premier.pk, second.pk)
        self.assertEqual(DossierFacturationAbonnement.objects.count(), 1)

    def test_repetition_conserve_date(self):
        premier, _ = self.preparer()
        second, _ = self.preparer()
        self.assertEqual(premier.cree_le, second.cree_le)

    def test_changement_offre_ne_change_pas_instantane(self):
        premier, _ = self.preparer()
        OffreAbonnement.objects.filter(pk=self.offre.pk).update(nom="Nouveau nom", prix=Decimal("4000"))
        second, _ = self.preparer()
        self.assertEqual(second.nom_offre, premier.nom_offre)
        self.assertEqual(second.montant_commande, Decimal("3000"))

    def test_changement_email_ne_reecrit_pas_dossier(self):
        premier, _ = self.preparer()
        Proprietaire.objects.filter(pk=self.proprietaire.pk).update(email="nouvelle@example.com")
        second, _ = self.preparer()
        self.assertEqual(second.email_destinataire, premier.email_destinataire)

    def test_paiement_en_attente_refuse(self):
        self.paiement.abonnement = None
        self.paiement.attribution_effectuee_le = None
        self.paiement.statut = "en_attente"
        self.paiement.paiement_confirme_le = None
        self.paiement.save()
        with self.assertRaises(ValidationError):
            self.preparer()
        self.assertEqual(DossierFacturationAbonnement.objects.count(), 0)

    def test_paiement_test_refuse(self):
        self.paiement.environnement = "test"
        self.paiement.save(update_fields=["environnement"])
        with self.assertRaises(ValidationError):
            self.preparer()

    def test_prestataire_historique_refuse(self):
        self.paiement.prestataire = "paydunya"
        self.paiement.save(update_fields=["prestataire"])
        with self.assertRaises(ValidationError):
            self.preparer()

    def test_montant_verifie_incorrect_refuse(self):
        self.paiement.montant_verifie = Decimal("103")
        self.paiement.save(update_fields=["montant_verifie"])
        with self.assertRaises(ValidationError):
            self.preparer()

    def test_alerte_bloquante_refusee(self):
        self.paiement.a_verifier = True
        self.paiement.motif_verification = "Examen manuel"
        self.paiement.save()
        with self.assertRaises(ValidationError):
            self.preparer()

    def test_attribution_absente_refusee(self):
        self.paiement.abonnement = None
        self.paiement.attribution_effectuee_le = None
        self.paiement.save()
        with self.assertRaises(ValidationError):
            self.preparer()

    def test_commande_non_rattachee_a_periode_refusee(self):
        CommandeAbonnement.objects.filter(pk=self.paiement.commande_id).update(abonnement=None)
        with self.assertRaises(ValidationError):
            self.preparer()

    def test_autre_proprietaire_refuse(self):
        with self.assertRaises(ValidationError):
            preparer_dossier_facturation(proprietaire_id=self.proprietaire.pk + 100000, transaction_id=self.paiement.pk)

    def test_email_non_verifie_refuse(self):
        Proprietaire.objects.filter(pk=self.proprietaire.pk).update(email_verifie_le=None)
        with self.assertRaises(ValidationError):
            self.preparer()

    def test_aucun_mail_reseau_ou_token_dans_dossier(self):
        mail.get_connection()
        avant = len(mail.outbox)
        with patch("httpx.Client", side_effect=AssertionError("Reseau interdit")), patch("django.core.mail.send_mail", side_effect=AssertionError("Envoi interdit")):
            dossier, _ = self.preparer()
        self.assertEqual(len(mail.outbox), avant)
        self.assertNotIn(self.paiement.reference_prestataire, serializers.serialize("json", [dossier]))

    def test_autre_paiement_meme_commande_ne_cree_pas_dossier(self):
        self.preparer()
        autre = TransactionAbonnement.objects.create(**{
            nom: getattr(self.paiement, nom) for nom in (
                "proprietaire_id", "offre_id", "commande_id", "nom_offre_applique",
                "type_offre_applique", "montant", "devise", "environnement", "prestataire",
            )
        })
        with self.assertRaises(ValidationError):
            preparer_dossier_facturation(proprietaire_id=self.proprietaire.pk, transaction_id=autre.pk)
        self.assertEqual(DossierFacturationAbonnement.objects.count(), 1)

    @override_settings(FACTURATION_PREPARATION_ENABLED=False)
    def test_preparation_desactivee(self):
        with self.assertRaises(ImproperlyConfigured):
            self.preparer()

    def test_transaction_externe_refusee(self):
        with transaction.atomic():
            with self.assertRaises(ImproperlyConfigured):
                self.preparer()
