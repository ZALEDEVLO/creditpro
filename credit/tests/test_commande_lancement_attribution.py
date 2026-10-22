from datetime import timedelta
from decimal import Decimal
from uuid import uuid4
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from credit.models import (
    Abonnement, CommandeAbonnement, NotificationAbonnement,
    OffreAbonnement, ParametresAbonnement, Proprietaire, TransactionAbonnement,
)
from credit.transaction_abonnement_services import preparer_transaction_abonnement
from credit.abonnement_reprise_services import reprendre_transaction_abonnement
from credit.paydunya_lancement_services import lancer_paiement_abonnement
from credit.abonnement_attribution_services import attribuer_periode_transaction
from credit.paydunya_services import ErreurPayDunya


REGLAGES = dict(
    DEBUG=True, PAYDUNYA_DEPLOYMENT_ENVIRONMENT="development",
    PAYDUNYA_MODE="test", PAYDUNYA_ENABLED=True,
    PAYDUNYA_TEST_ATTRIBUTION_ENABLED=True,
    PAYDUNYA_PUBLIC_BASE_URL="https://creditpro.example.test",
    PAYDUNYA_REPRISE_DELAI_SECONDES=600,
    PAYDUNYA_REPRISE_MAX_TENTATIVES=5,
)


class DonneesCommandeMixin:
    def setUp(self):
        super().setUp()
        reseau = patch("httpx.Client", side_effect=AssertionError("Reseau reel interdit"))
        self.http = reseau.start()
        self.addCleanup(reseau.stop)
        user = get_user_model().objects.create_user(username="commande_protegee")
        self.proprietaire = Proprietaire.objects.create(
            utilisateur=user, nom="Proprietaire", email="protege@example.test",
            email_verifie_le=timezone.now(), actif=True,
        )
        ParametresAbonnement.objects.get_or_create(pk=1)
        self.offre = OffreAbonnement.objects.create(
            code="mensuel-protege", nom="Mensuel", type_offre="mensuelle",
            prix=Decimal("3000"), active=True,
        )
        self.paiement, _ = preparer_transaction_abonnement(
            proprietaire_id=self.proprietaire.pk, offre_code=self.offre.code,
        )

    def seconde_tentative(self):
        TransactionAbonnement.objects.filter(pk=self.paiement.pk).update(
            statut="creation_en_cours", creation_resultat_incertain=True,
            a_verifier=True, motif_verification="Creation PayDunya a examiner : reseau_indisponible",
            modifie_le=timezone.now() - timedelta(seconds=900),
        )
        paiement, _ = reprendre_transaction_abonnement(
            proprietaire_id=self.proprietaire.pk, transaction_id=self.paiement.pk,
            risque_accepte=True,
        )
        return paiement

    def confirmer_pour_test(self, paiement):
        # Fixture seulement : simule les preuves deja validees par consultation serveur.
        maintenant = timezone.now()
        token = "test_" + uuid4().hex
        TransactionAbonnement.objects.filter(pk=paiement.pk).update(
            statut="payee", paiement_confirme_le=maintenant,
            statut_prestataire="completed", dernier_code_prestataire="00",
            montant_verifie=paiement.montant, reference_prestataire=token,
            derniere_verification_reussie_le=maintenant,
            creation_resultat_incertain=False, a_verifier=False, motif_verification="",
        )
        paiement.refresh_from_db()

    def attribuer(self, paiement):
        return attribuer_periode_transaction(
            proprietaire_id=self.proprietaire.pk, transaction_id=paiement.pk,
        )

    def assert_code(self, attendu, fonction, type_erreur=ValidationError):
        with self.assertRaises(type_erreur) as contexte:
            fonction()
        self.assertEqual(contexte.exception.code, attendu)


@override_settings(**REGLAGES)
class LancementCommandeTests(DonneesCommandeMixin, TransactionTestCase):
    def setUp(self):
        super().setUp()
        config = patch("credit.paydunya_lancement_services._configuration", return_value={})
        config.start()
        self.addCleanup(config.stop)
        api = patch("credit.paydunya_lancement_services.creer_facture_sandbox")
        self.api = api.start()
        self.addCleanup(api.stop)
        self.token = "test_" + uuid4().hex
        self.resultat = {
            "token": self.token,
            "url_paiement": "https://app.paydunya.com/sandbox-checkout/invoice/" + self.token,
            "response_code": "00",
        }
        self.api.return_value = self.resultat

    def lancer(self, paiement=None):
        paiement = paiement or self.paiement
        base = "https://creditpro.example.test"
        return lancer_paiement_abonnement(
            proprietaire_id=self.proprietaire.pk, transaction_id=paiement.pk,
            callback_url=base + "/ipn/", return_url=base + "/retour/",
            cancel_url=base + "/annulation/",
        )

    def test_lancement_enregistre_facture_sans_attribution(self):
        paiement, existante = self.lancer()
        self.assertFalse(existante)
        self.assertEqual(paiement.statut, "en_attente")
        self.assertEqual(paiement.reference_prestataire, self.token)
        self.assertEqual(Abonnement.objects.count(), 0)
        self.assertEqual(self.api.call_count, 1)
        self.http.assert_not_called()

    def test_repetition_reutilise_facture_sans_second_appel(self):
        self.lancer()
        paiement, existante = self.lancer()
        self.assertTrue(existante)
        self.assertEqual(paiement.reference_prestataire, self.token)
        self.assertEqual(self.api.call_count, 1)

    def test_ancienne_tentative_remplacee_ne_peut_plus_etre_lancee(self):
        self.seconde_tentative()
        self.assert_code("tentative_remplacee", lambda: self.lancer())
        self.api.assert_not_called()

    def test_nouvelle_tentative_peut_etre_lancee(self):
        nouvelle = self.seconde_tentative()
        paiement, _ = self.lancer(nouvelle)
        self.assertEqual(paiement.pk, nouvelle.pk)
        self.assertEqual(self.api.call_count, 1)

    def test_confirmation_ancienne_bloque_lancement_nouvelle(self):
        nouvelle = self.seconde_tentative()
        self.confirmer_pour_test(self.paiement)
        self.assert_code("paiement_deja_confirme", lambda: self.lancer(nouvelle))
        self.api.assert_not_called()
        nouvelle.refresh_from_db()
        self.assertEqual(nouvelle.statut, "preparee")

    def test_creation_en_cours_non_relancee(self):
        TransactionAbonnement.objects.filter(pk=self.paiement.pk).update(statut="creation_en_cours")
        self.assert_code("lancement_non_autorise", lambda: self.lancer())
        self.api.assert_not_called()

    def test_codes_refus_conserves_sans_corps_brut(self):
        self.api.side_effect = ErreurPayDunya(
            "reponse_non_acceptee", creation_incertaine=True,
            http_prestataire=403, code_prestataire="1001",
        )
        self.assert_code("reponse_non_acceptee", lambda: self.lancer(), ErreurPayDunya)
        self.paiement.refresh_from_db()
        self.assertIn("HTTP=403", self.paiement.motif_verification)
        self.assertIn("code=1001", self.paiement.motif_verification)
        self.assertTrue(self.paiement.creation_resultat_incertain)
        self.assertTrue(self.paiement.a_verifier)

    def test_appel_api_hors_transaction_base(self):
        def api_simulee(**kwargs):
            self.assertFalse(connection.in_atomic_block)
            self.assertTrue(connection.get_autocommit())
            return self.resultat
        self.api.side_effect = api_simulee
        self.lancer()

    def test_retour_tardif_conserve_facture_sans_redirect_silencieux(self):
        def api_simulee(**kwargs):
            TransactionAbonnement.objects.filter(pk=self.paiement.pk).update(
                modifie_le=timezone.now() - timedelta(seconds=900),
            )
            reprendre_transaction_abonnement(
                proprietaire_id=self.proprietaire.pk, transaction_id=self.paiement.pk,
                risque_accepte=True,
            )
            return self.resultat
        self.api.side_effect = api_simulee
        self.assert_code("facture_tardive_a_rapprocher", lambda: self.lancer(), ErreurPayDunya)
        self.paiement.refresh_from_db()
        self.assertEqual(self.paiement.reference_prestataire, self.token)
        self.assertEqual(self.paiement.statut, "en_attente")
        self.assertTrue(self.paiement.a_verifier)
        self.assertEqual(TransactionAbonnement.objects.count(), 2)
        self.assertEqual(Abonnement.objects.count(), 0)

    def test_echec_validation_apres_creation_conserve_token(self):
        erreur = ValidationError("Validation simulee apres reponse API")
        with patch.object(TransactionAbonnement, "full_clean", autospec=True,
                          side_effect=[None, erreur]):
            self.assert_code("enregistrement_facture_non_abouti", lambda: self.lancer(), ErreurPayDunya)
        self.paiement.refresh_from_db()
        self.assertEqual(self.paiement.reference_prestataire, self.token)
        self.assertEqual(self.paiement.statut, "creation_en_cours")
        self.assertTrue(self.paiement.creation_resultat_incertain)
        self.assertIn("HTTP=200", self.paiement.motif_verification)


@override_settings(**REGLAGES)
class AttributionCommandeTests(DonneesCommandeMixin, TestCase):
    def test_paiement_non_confirme_ne_donne_aucune_periode(self):
        self.assert_code("preuves_paiement_incompletes", lambda: self.attribuer(self.paiement))
        self.assertEqual(Abonnement.objects.count(), 0)

    def test_paiement_confirme_attribue_a_transaction_et_commande(self):
        self.confirmer_pour_test(self.paiement)
        periode, creee = self.attribuer(self.paiement)
        self.assertTrue(creee)
        self.paiement.refresh_from_db()
        self.assertEqual(self.paiement.abonnement_id, periode.pk)
        self.assertEqual(self.paiement.commande.abonnement_id, periode.pk)
        self.assertEqual(Abonnement.objects.count(), 1)
        self.http.assert_not_called()

    def test_repetition_ne_change_pas_periode_ni_dates(self):
        self.confirmer_pour_test(self.paiement)
        periode, _ = self.attribuer(self.paiement)
        dates = (periode.debut_le, periode.echeance_le, periode.fin_grace_le)
        repetee, creee = self.attribuer(self.paiement)
        self.assertFalse(creee)
        self.assertEqual(repetee.pk, periode.pk)
        self.assertEqual((repetee.debut_le, repetee.echeance_le, repetee.fin_grace_le), dates)
        self.assertEqual(Abonnement.objects.count(), 1)
        self.assertEqual(NotificationAbonnement.objects.filter(type_notification="abonnement_attribue").count(), 1)

    def test_deux_paiements_meme_commande_une_seule_periode(self):
        nouvelle = self.seconde_tentative()
        self.confirmer_pour_test(self.paiement)
        self.confirmer_pour_test(nouvelle)
        periode, _ = self.attribuer(self.paiement)
        self.assert_code("paiement_supplementaire", lambda: self.attribuer(nouvelle))
        nouvelle.refresh_from_db()
        self.assertEqual(nouvelle.statut, "payee")
        self.assertIsNotNone(nouvelle.paiement_confirme_le)
        self.assertIsNone(nouvelle.abonnement_id)
        self.assertTrue(nouvelle.a_verifier)
        self.assertTrue(nouvelle.motif_verification.startswith("Paiement supplementaire : "))
        self.assertEqual(nouvelle.commande.abonnement_id, periode.pk)
        self.assertEqual(Abonnement.objects.count(), 1)

    def test_ancienne_tentative_payee_apres_nouvelle_signalee(self):
        nouvelle = self.seconde_tentative()
        self.confirmer_pour_test(nouvelle)
        periode, _ = self.attribuer(nouvelle)
        self.confirmer_pour_test(self.paiement)
        self.assert_code("paiement_supplementaire", lambda: self.attribuer(self.paiement))
        self.assertEqual(Abonnement.objects.count(), 1)
        self.assertEqual(CommandeAbonnement.objects.get(pk=nouvelle.commande_id).abonnement_id, periode.pk)

    def test_repetition_paiement_supplementaire_ne_cree_pas_periode(self):
        nouvelle = self.seconde_tentative()
        self.confirmer_pour_test(self.paiement)
        self.confirmer_pour_test(nouvelle)
        self.attribuer(self.paiement)
        self.assert_code("paiement_supplementaire", lambda: self.attribuer(nouvelle))
        self.assert_code("paiement_a_verifier", lambda: self.attribuer(nouvelle))
        self.assertEqual(Abonnement.objects.count(), 1)
        self.assertEqual(NotificationAbonnement.objects.filter(
            transaction=nouvelle, type_notification="verification_requise").count(), 1)

    def test_montant_incoherent_refuse(self):
        self.confirmer_pour_test(self.paiement)
        TransactionAbonnement.objects.filter(pk=self.paiement.pk).update(montant_verifie=Decimal("1"))
        self.assert_code("preuves_paiement_incompletes", lambda: self.attribuer(self.paiement))
        self.assertEqual(Abonnement.objects.count(), 0)

    def test_commande_incoherente_refuse(self):
        self.confirmer_pour_test(self.paiement)
        CommandeAbonnement.objects.filter(pk=self.paiement.commande_id).update(montant=Decimal("4000"))
        self.assert_code("commande_non_correspondante", lambda: self.attribuer(self.paiement))
        self.assertEqual(Abonnement.objects.count(), 0)

    def test_ancienne_transaction_sans_commande_rattachee_individuellement(self):
        commande_id = self.paiement.commande_id
        TransactionAbonnement.objects.filter(pk=self.paiement.pk).update(commande=None)
        CommandeAbonnement.objects.filter(pk=commande_id).delete()
        self.confirmer_pour_test(self.paiement)
        periode, creee = self.attribuer(self.paiement)
        self.assertTrue(creee)
        self.paiement.refresh_from_db()
        self.assertIsNotNone(self.paiement.commande_id)
        self.assertEqual(self.paiement.commande.abonnement_id, periode.pk)

    def test_echec_enregistrement_commande_annule_attribution_partielle(self):
        self.confirmer_pour_test(self.paiement)
        with patch.object(CommandeAbonnement, "save", side_effect=ValidationError(
            "Sauvegarde simulee impossible", code="sauvegarde_commande_impossible"
        )):
            self.assert_code("sauvegarde_commande_impossible", lambda: self.attribuer(self.paiement))
        self.paiement.refresh_from_db()
        self.assertEqual(Abonnement.objects.count(), 0)
        self.assertIsNone(self.paiement.abonnement_id)
        self.assertIsNone(self.paiement.commande.abonnement_id)
        self.assertEqual(self.paiement.statut, "payee")
        self.assertTrue(self.paiement.a_verifier)
