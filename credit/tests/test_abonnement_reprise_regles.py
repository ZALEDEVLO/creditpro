import unittest
from credit.abonnement_reprise_regles import decider_reprise


class ReglesRepriseTests(unittest.TestCase):
    def decision(self, statut, **kwargs):
        return decider_reprise(statut=statut, **kwargs)

    def test_preparation_reutilisee(self):
        self.assertEqual(self.decision("preparee").action, "utiliser_preparation")

    def test_facture_connue_continuee(self):
        self.assertEqual(self.decision("en_attente", lien_valide=True).action, "continuer")

    def test_facture_connue_continuee_meme_a_la_limite(self):
        self.assertEqual(self.decision("en_attente", lien_valide=True, nombre_tentatives=5).action, "continuer")

    def test_facture_sans_lien_a_examiner(self):
        self.assertEqual(self.decision("en_attente").action, "examiner")

    def test_creation_recente_bloquee(self):
        self.assertEqual(self.decision("creation_en_cours", age_tentative_secondes=599).action, "attendre")

    def test_incertain_demande_acceptation(self):
        d = self.decision("creation_en_cours", creation_incertaine=True, a_verifier=True, age_tentative_secondes=600)
        self.assertEqual(d.action, "confirmer_risque")
        self.assertTrue(d.risque_double_paiement)

    def test_incertain_accepte_apres_delai(self):
        d = self.decision("creation_en_cours", creation_incertaine=True, a_verifier=True, age_tentative_secondes=600, risque_accepte=True)
        self.assertEqual(d.action, "nouvelle_tentative")
        self.assertTrue(d.risque_double_paiement)

    def test_acceptation_ne_supprime_pas_delai(self):
        self.assertEqual(self.decision("creation_en_cours", risque_accepte=True).action, "attendre")

    def test_limite_incertaine_non_contournable(self):
        d = self.decision("creation_en_cours", creation_incertaine=True, age_tentative_secondes=900, nombre_tentatives=5, risque_accepte=True)
        self.assertEqual(d.action, "examiner")

    def test_echec_final_repris(self):
        self.assertEqual(self.decision("echouee").action, "nouvelle_tentative")

    def test_annulation_finale_reprise(self):
        self.assertEqual(self.decision("annulee").action, "nouvelle_tentative")

    def test_anomalie_non_effacee(self):
        self.assertEqual(self.decision("echouee", a_verifier=True).action, "examiner")

    def test_incertain_prime_sur_echec_apparent(self):
        self.assertEqual(self.decision("echouee", creation_incertaine=True).action, "attendre")

    def test_limite_echec(self):
        self.assertEqual(self.decision("echouee", nombre_tentatives=5).action, "examiner")

    def test_paiement_confirme_interdit_nouvelle_tentative(self):
        self.assertEqual(self.decision("payee", risque_accepte=True).action, "verifier_attribution")

    def test_commande_payee_prime_sur_autre_echec(self):
        self.assertEqual(self.decision("echouee", commande_payee=True).action, "verifier_attribution")

    def test_confirmation_locale_prime_sur_statut_ancien(self):
        self.assertEqual(self.decision("creation_en_cours", paiement_confirme=True).action, "verifier_attribution")

    def test_seuils_configurables(self):
        d = self.decision("creation_en_cours", age_tentative_secondes=60, delai_incertain_secondes=60)
        self.assertEqual(d.action, "confirmer_risque")

    def test_statut_inconnu_refuse(self):
        with self.assertRaises(ValueError):
            self.decision("inconnu")

    def test_age_negatif_refuse(self):
        with self.assertRaises(ValueError):
            self.decision("echouee", age_tentative_secondes=-1)

    def test_chaine_booleenne_refusee(self):
        with self.assertRaises(ValueError):
            self.decision("echouee", commande_payee="False")

    def test_compteur_booleen_refuse(self):
        with self.assertRaises(ValueError):
            self.decision("echouee", nombre_tentatives=True)
