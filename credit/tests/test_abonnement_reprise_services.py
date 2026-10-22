from datetime import timedelta
from decimal import Decimal
from uuid import uuid4
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.utils import timezone

from credit.models import (
    CommandeAbonnement, TransactionAbonnement, Proprietaire,
    OffreAbonnement, ParametresAbonnement, Abonnement,
)
from credit.transaction_abonnement_services import preparer_transaction_abonnement
from credit.abonnement_reprise_services import reprendre_transaction_abonnement


@override_settings(
    DEBUG=True, PAYDUNYA_DEPLOYMENT_ENVIRONMENT="development",
    PAYDUNYA_MODE="test", PAYDUNYA_ENABLED=True,
    PAYDUNYA_REPRISE_DELAI_SECONDES=600,
    PAYDUNYA_REPRISE_MAX_TENTATIVES=5,
)
class ServicesRepriseCommandeTests(TestCase):
    def setUp(self):
        self.interdiction_reseau = patch(
            "httpx.Client", side_effect=AssertionError("Aucun appel reseau autorise")
        )
        self.client_http = self.interdiction_reseau.start()
        self.addCleanup(self.interdiction_reseau.stop)
        self.utilisateur = get_user_model().objects.create_user(
            username="test_reprise", password="mot-de-passe-test-uniquement"
        )
        self.proprietaire = Proprietaire.objects.create(
            utilisateur=self.utilisateur, nom="Proprietaire test",
            email="reprise@example.test", email_verifie_le=timezone.now(), actif=True,
        )
        ParametresAbonnement.objects.get_or_create(pk=1)
        self.offre = OffreAbonnement.objects.create(
            code="mensuel-reprise", nom="Mensuel", type_offre="mensuelle",
            prix=Decimal("3000"), active=True,
        )

    def preparer(self, offre=None):
        return preparer_transaction_abonnement(
            proprietaire_id=self.proprietaire.pk,
            offre_code=(offre or self.offre).code,
        )

    def reprendre(self, paiement, accepte=False):
        return reprendre_transaction_abonnement(
            proprietaire_id=self.proprietaire.pk, transaction_id=paiement.pk,
            risque_accepte=accepte,
        )

    def incertain(self, paiement, ancien=True):
        TransactionAbonnement.objects.filter(pk=paiement.pk).update(
            statut="creation_en_cours", a_verifier=True,
            motif_verification="Creation PayDunya a examiner : reseau_indisponible",
            creation_resultat_incertain=True,
            modifie_le=timezone.now() - timedelta(seconds=900 if ancien else 0),
        )
        paiement.refresh_from_db()

    def echec_verifie(self, paiement):
        TransactionAbonnement.objects.filter(pk=paiement.pk).update(
            statut="echouee", reference_prestataire="test_" + uuid4().hex,
            statut_prestataire="failed", dernier_code_prestataire="00",
            montant_verifie=paiement.montant,
            derniere_verification_reussie_le=timezone.now(),
            a_verifier=False, motif_verification="", creation_resultat_incertain=False,
        )
        paiement.refresh_from_db()

    def assert_erreur(self, code, fonction):
        with self.assertRaises(ValidationError) as contexte:
            fonction()
        self.assertEqual(contexte.exception.code, code)

    def test_preparation_cree_commande_et_tentative(self):
        paiement, creee = self.preparer()
        self.assertTrue(creee)
        self.assertIsNotNone(paiement.commande_id)
        self.assertEqual(CommandeAbonnement.objects.count(), 1)
        self.assertEqual(paiement.commande.montant, Decimal("3000"))
        self.assertEqual(Abonnement.objects.count(), 0)
        self.client_http.assert_not_called()

    def test_preparation_repetee_retrouve_tentative(self):
        premiere, _ = self.preparer()
        seconde, creee = self.preparer()
        self.assertFalse(creee)
        self.assertEqual(premiere.pk, seconde.pk)
        self.assertEqual(TransactionAbonnement.objects.count(), 1)

    def test_incertaine_ne_declenche_pas_nouvelle_creation_depuis_offres(self):
        paiement, _ = self.preparer()
        self.incertain(paiement)
        retrouvee, creee = self.preparer()
        self.assertEqual(retrouvee.pk, paiement.pk)
        self.assertFalse(creee)
        self.assertEqual(TransactionAbonnement.objects.count(), 1)

    def test_reprise_preparation_reutilise(self):
        paiement, _ = self.preparer()
        retrouvee, creee = self.reprendre(paiement)
        self.assertEqual(retrouvee.pk, paiement.pk)
        self.assertFalse(creee)

    def test_echec_verifie_cree_nouvelle_reference_meme_commande(self):
        paiement, _ = self.preparer()
        self.echec_verifie(paiement)
        nouvelle, creee = self.reprendre(paiement)
        self.assertTrue(creee)
        self.assertNotEqual(nouvelle.pk, paiement.pk)
        self.assertEqual(nouvelle.commande_id, paiement.commande_id)
        self.assertEqual(nouvelle.statut, "preparee")
        self.assertIsNone(nouvelle.reference_prestataire)
        self.assertFalse(nouvelle.a_verifier)
        self.assertEqual(Abonnement.objects.count(), 0)

    def test_second_post_sur_ancienne_tentative_retrouve_la_nouvelle(self):
        paiement, _ = self.preparer()
        self.echec_verifie(paiement)
        nouvelle, _ = self.reprendre(paiement)
        repetee, creee = self.reprendre(paiement)
        self.assertEqual(repetee.pk, nouvelle.pk)
        self.assertFalse(creee)
        self.assertEqual(TransactionAbonnement.objects.count(), 2)

    def test_incertain_recent_bloque_meme_si_risque_accepte(self):
        paiement, _ = self.preparer()
        self.incertain(paiement, ancien=False)
        self.assert_erreur("creation_recente_ou_incertaine", lambda: self.reprendre(paiement, True))
        self.assertEqual(TransactionAbonnement.objects.count(), 1)

    def test_incertain_ancien_exige_acceptation(self):
        paiement, _ = self.preparer()
        self.incertain(paiement)
        self.assert_erreur("ancienne_facture_possiblement_payable", lambda: self.reprendre(paiement))

    def test_incertain_accepte_conserve_ancienne_alerte(self):
        paiement, _ = self.preparer()
        self.incertain(paiement)
        motif = paiement.motif_verification
        nouvelle, creee = self.reprendre(paiement, True)
        paiement.refresh_from_db()
        self.assertTrue(creee)
        self.assertEqual(paiement.statut, "creation_en_cours")
        self.assertTrue(paiement.a_verifier)
        self.assertTrue(paiement.creation_resultat_incertain)
        self.assertEqual(paiement.motif_verification, motif)
        self.assertEqual(nouvelle.commande_id, paiement.commande_id)

    def test_incertain_ancien_persiste_apres_echec_tentative_suivante(self):
        paiement, _ = self.preparer()
        self.incertain(paiement)
        nouvelle, _ = self.reprendre(paiement, True)
        self.echec_verifie(nouvelle)
        self.assert_erreur("ancienne_facture_possiblement_payable", lambda: self.reprendre(nouvelle))
        troisieme, creee = self.reprendre(nouvelle, True)
        self.assertTrue(creee)
        self.assertEqual(troisieme.commande_id, paiement.commande_id)

    def test_echec_sans_preuve_serveur_refuse(self):
        paiement, _ = self.preparer()
        TransactionAbonnement.objects.filter(pk=paiement.pk).update(statut="echouee")
        self.assert_erreur("etat_final_non_verifie", lambda: self.reprendre(paiement))

    def test_anomalie_non_financiere_non_effacee(self):
        paiement, _ = self.preparer()
        TransactionAbonnement.objects.filter(pk=paiement.pk).update(
            a_verifier=True, motif_verification="Verification PayDunya : montant_non_correspondant"
        )
        self.assert_erreur("anomalie_a_rapprocher", lambda: self.reprendre(paiement, True))

    def test_paiement_confirme_bloque_toute_reprise_de_la_commande(self):
        paiement, _ = self.preparer()
        self.echec_verifie(paiement)
        nouvelle, _ = self.reprendre(paiement)
        TransactionAbonnement.objects.filter(pk=paiement.pk).update(
            statut="payee", paiement_confirme_le=timezone.now()
        )
        self.assert_erreur("paiement_deja_confirme", lambda: self.reprendre(nouvelle, True))
        self.assertEqual(TransactionAbonnement.objects.count(), 2)

    @override_settings(PAYDUNYA_REPRISE_MAX_TENTATIVES=2)
    def test_limite_tentatives_appliquee(self):
        paiement, _ = self.preparer()
        self.echec_verifie(paiement)
        nouvelle, _ = self.reprendre(paiement)
        self.echec_verifie(nouvelle)
        self.assert_erreur("limite_tentatives_atteinte", lambda: self.reprendre(nouvelle))

    def test_facture_valide_en_attente_reutilisee(self):
        paiement, _ = self.preparer()
        token = "test_" + uuid4().hex
        TransactionAbonnement.objects.filter(pk=paiement.pk).update(
            statut="en_attente", reference_prestataire=token,
            url_paiement="https://app.paydunya.com/sandbox-checkout/invoice/" + token,
        )
        retrouvee, creee = self.reprendre(paiement)
        self.assertEqual(retrouvee.pk, paiement.pk)
        self.assertFalse(creee)

    def test_autre_proprietaire_ne_peut_pas_reprendre(self):
        paiement, _ = self.preparer()
        autre_user = get_user_model().objects.create_user(username="autre_reprise")
        autre = Proprietaire.objects.create(
            utilisateur=autre_user, nom="Autre", email="autre@example.test",
            email_verifie_le=timezone.now(), actif=True,
        )
        self.assert_erreur("transaction_introuvable", lambda: reprendre_transaction_abonnement(
            proprietaire_id=autre.pk, transaction_id=paiement.pk
        ))

    def test_autre_offre_non_bloquee_par_incertain(self):
        paiement, _ = self.preparer()
        self.incertain(paiement)
        autre = OffreAbonnement.objects.create(
            code="annuel-reprise", nom="Annuel", type_offre="annuelle",
            prix=Decimal("30000"), active=True,
        )
        nouvelle, creee = self.preparer(autre)
        self.assertTrue(creee)
        self.assertNotEqual(nouvelle.commande_id, paiement.commande_id)

    def test_ancienne_transaction_rattachee_sans_changer_diagnostic(self):
        paiement, _ = self.preparer()
        commande_id = paiement.commande_id
        TransactionAbonnement.objects.filter(pk=paiement.pk).update(commande=None)
        CommandeAbonnement.objects.filter(pk=commande_id).delete()
        self.incertain(paiement)
        motif = paiement.motif_verification
        nouvelle, creee = self.reprendre(paiement, True)
        paiement.refresh_from_db()
        self.assertTrue(creee)
        self.assertIsNotNone(paiement.commande_id)
        self.assertEqual(nouvelle.commande_id, paiement.commande_id)
        self.assertEqual(paiement.motif_verification, motif)
        self.assertTrue(paiement.creation_resultat_incertain)

    def test_une_commande_par_historique_pas_fusion_sur_prix(self):
        paiement, _ = self.preparer()
        self.echec_verifie(paiement)
        ancienne = TransactionAbonnement.objects.create(
            proprietaire=self.proprietaire, offre=self.offre,
            nom_offre_applique="Mensuel", type_offre_applique="mensuelle",
            montant=Decimal("3000"), devise="XOF", environnement="test",
            email_facturation=self.proprietaire.email,
        )
        retrouvee, creee = self.reprendre(ancienne)
        retrouvee.refresh_from_db()
        self.assertFalse(creee)
        self.assertNotEqual(retrouvee.commande_id, paiement.commande_id)

    def test_acceptation_texte_refusee(self):
        paiement, _ = self.preparer()
        self.assert_erreur("acceptation_invalide", lambda: self.reprendre(paiement, "oui"))
