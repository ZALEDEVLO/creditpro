from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from credit.models import (
    Abonnement, Client, Dette, DetteFournisseur, Fournisseur,
    Paiement, Proprietaire, ReglementFournisseur, StatutPaiement,
)
from credit.paiement_services import annuler_encaissement, comptabiliser_dette
from credit.reglement_fournisseur_services import (
    annuler_reglement_fournisseur, comptabiliser_dette_fournisseur,
)
from credit.tests.abonnement_fixtures import preparer_abonnements_mouvements
from credit.views import PREUVE_CONNEXION


class FichesCourantesTests(TestCase):
    def setUp(self):
        self.utilisateur = get_user_model().objects.create_user(username="fiches_courantes", password=None)
        self.proprietaire = Proprietaire.objects.create(
            utilisateur=self.utilisateur, nom="Espace test",
            email="fiches-courantes@example.com", email_verifie_le=timezone.now(),
        )
        preparer_abonnements_mouvements(self.proprietaire)
        self.client.force_login(self.utilisateur)
        session = self.client.session
        session[PREUVE_CONNEXION] = {
            "utilisateur_id": str(self.utilisateur.pk),
            "email": self.proprietaire.email,
            "email_verifie_le": self.proprietaire.email_verifie_le.isoformat(),
        }
        session.save()
        self.cas = []
        configurations = [
            ("client", Client, Dette, Paiement, "credit:client_detail", "total_recu", comptabiliser_dette, annuler_encaissement, "paiement_id"),
            ("fournisseur", Fournisseur, DetteFournisseur, ReglementFournisseur, "credit:fournisseur_detail", "total_verse", comptabiliser_dette_fournisseur, annuler_reglement_fournisseur, "reglement_id"),
        ]
        for relation, fiche_modele, dette_modele, mouvement_modele, route, total_prop, classer, annuler, argument in configurations:
            fiche = fiche_modele.objects.create(proprietaire=self.proprietaire, nom=relation, telephone="770000001")
            cas = dict(relation=relation, fiche_modele=fiche_modele, dette_modele=dette_modele,
                       mouvement_modele=mouvement_modele, route=route, fiche=fiche,
                       total_prop=total_prop, classer=classer, annuler=annuler, argument=argument)
            cas["ouverte"] = dette_modele.objects.create(**{relation: fiche}, montant=Decimal("100"))
            cas["soldee"] = dette_modele.objects.create(**{relation: fiche}, montant=Decimal("80"))
            cas["archivee"] = dette_modele.objects.create(
                **{relation: fiche}, montant=Decimal("200"), comptabilisee_le=timezone.now(),
            )
            cas["partiel"] = mouvement_modele.objects.create(dette=cas["ouverte"], montant=Decimal("30"))
            cas["annule"] = mouvement_modele.objects.create(
                dette=cas["ouverte"], montant=Decimal("11"), statut=StatutPaiement.ANNULE,
                motif_annulation="Erreur de test", annule_le=timezone.now(),
            )
            cas["integral"] = mouvement_modele.objects.create(dette=cas["soldee"], montant=Decimal("80"))
            cas["ancien"] = mouvement_modele.objects.create(dette=cas["archivee"], montant=Decimal("200"))
            self.cas.append(cas)

    def reponse(self, cas, fiche=None):
        return self.client.get(reverse(cas["route"], args=[(fiche or cas["fiche"]).pk]))

    def verifier_totaux(self, response, dettes, mouvements, reste):
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["total_dettes_courantes"], Decimal(dettes))
        self.assertEqual(response.context["total_mouvements_courants"], Decimal(mouvements))
        self.assertEqual(response.context["reste_courant"], Decimal(reste))

    def test_compteurs_excluent_archives_et_mouvements_annules(self):
        for cas in self.cas:
            with self.subTest(relation=cas["relation"]):
                self.verifier_totaux(self.reponse(cas), "180", "110", "70")

    def test_liste_uniquement_soldes_positifs(self):
        for cas in self.cas:
            with self.subTest(relation=cas["relation"]):
                response = self.reponse(cas)
                dettes = list(response.context["dettes"])
                self.assertEqual([d.pk for d in dettes], [cas["ouverte"].pk])
                self.assertEqual(dettes[0].montant_valide_courant, Decimal("30"))
                self.assertEqual(dettes[0].solde_fiche_courant, Decimal("70"))

    def test_historique_inclut_soldees_et_annules_mais_pas_archives(self):
        for cas in self.cas:
            with self.subTest(relation=cas["relation"]):
                response = self.reponse(cas)
                self.assertEqual(
                    {m.pk for m in response.context["mouvements"]},
                    {cas["partiel"].pk, cas["annule"].pk, cas["integral"].pk},
                )
                self.assertContains(response, "Annul")

    def test_proprietes_historiques_des_modeles_inchangees(self):
        for cas in self.cas:
            self.assertEqual(cas["fiche"].total_dettes, Decimal("380"))
            self.assertEqual(getattr(cas["fiche"], cas["total_prop"]), Decimal("310"))
            self.reponse(cas)
            self.assertEqual(cas["fiche"].total_dettes, Decimal("380"))
            self.assertEqual(getattr(cas["fiche"], cas["total_prop"]), Decimal("310"))

    def test_plusieurs_mouvements_ne_multiplient_pas_les_dettes(self):
        for cas in self.cas:
            cas["mouvement_modele"].objects.create(dette=cas["ouverte"], montant=Decimal("5"))
            response = self.reponse(cas)
            self.verifier_totaux(response, "180", "115", "65")
            self.assertEqual([d.pk for d in response.context["dettes"]], [cas["ouverte"].pk])

    def test_dette_sans_mouvement_valide_reste_a_regler(self):
        for cas in self.cas:
            dette = cas["dette_modele"].objects.create(**{cas["relation"]: cas["fiche"]}, montant=Decimal("50"))
            cas["mouvement_modele"].objects.create(
                dette=dette, montant=Decimal("50"), statut=StatutPaiement.ANNULE,
                motif_annulation="Erreur", annule_le=timezone.now(),
            )
            response = self.reponse(cas)
            self.verifier_totaux(response, "230", "110", "120")
            self.assertEqual({d.pk for d in response.context["dettes"]}, {cas["ouverte"].pk, dette.pk})

    def test_excedent_exclu_liste_mais_compte_et_historique_conserves(self):
        for cas in self.cas:
            cas["mouvement_modele"].objects.create(dette=cas["ouverte"], montant=Decimal("80"))
            response = self.reponse(cas)
            self.verifier_totaux(response, "180", "190", "-10")
            self.assertEqual(list(response.context["dettes"]), [])
            self.assertEqual(len(list(response.context["mouvements"])), 4)

    def test_fiche_vide_compteurs_zero(self):
        for cas in self.cas:
            fiche = cas["fiche_modele"].objects.create(proprietaire=self.proprietaire, nom="Vide", telephone="770000002")
            response = self.reponse(cas, fiche)
            self.verifier_totaux(response, "0", "0", "0")
            self.assertEqual(list(response.context["dettes"]), [])
            self.assertEqual(list(response.context["mouvements"]), [])

    def test_autre_fiche_du_meme_espace_non_melangee(self):
        for cas in self.cas:
            fiche = cas["fiche_modele"].objects.create(proprietaire=self.proprietaire, nom="Autre fiche", telephone="770000003")
            dette = cas["dette_modele"].objects.create(**{cas["relation"]: fiche}, montant=Decimal("900"))
            cas["mouvement_modele"].objects.create(dette=dette, montant=Decimal("400"))
            response = self.reponse(cas)
            self.verifier_totaux(response, "180", "110", "70")
            self.assertEqual([d.pk for d in response.context["dettes"]], [cas["ouverte"].pk])

    def test_autre_proprietaire_inaccessible(self):
        utilisateur = get_user_model().objects.create_user(username="fiches_courantes_autre")
        autre = Proprietaire.objects.create(utilisateur=utilisateur, nom="Autre espace")
        for cas in self.cas:
            fiche = cas["fiche_modele"].objects.create(proprietaire=autre, nom="Etrangere", telephone="770000004")
            self.assertEqual(self.reponse(cas, fiche).status_code, 404)

    def test_comptabilisation_actualise_compteurs_et_historique(self):
        for cas in self.cas:
            cas["classer"](proprietaire_id=self.proprietaire.pk, dette_id=cas["soldee"].pk)
            response = self.reponse(cas)
            self.verifier_totaux(response, "100", "30", "70")
            self.assertEqual({m.pk for m in response.context["mouvements"]}, {cas["partiel"].pk, cas["annule"].pk})
            self.assertEqual(cas["mouvement_modele"].objects.count(), 4)

    def test_annulation_archivee_reintegre_compteurs_liste_et_historique(self):
        for cas in self.cas:
            cas["annuler"](
                proprietaire_id=self.proprietaire.pk,
                **{cas["argument"]: cas["ancien"].pk},
                motif_annulation="Correction de test",
            )
            response = self.reponse(cas)
            self.verifier_totaux(response, "380", "110", "270")
            self.assertEqual({d.pk for d in response.context["dettes"]}, {cas["ouverte"].pk, cas["archivee"].pk})
            self.assertIn(cas["ancien"].pk, {m.pk for m in response.context["mouvements"]})

    def test_annulation_soldee_non_classee_reaffiche_dette(self):
        for cas in self.cas:
            cas["annuler"](
                proprietaire_id=self.proprietaire.pk,
                **{cas["argument"]: cas["integral"].pk},
                motif_annulation="Correction de test",
            )
            response = self.reponse(cas)
            self.verifier_totaux(response, "180", "30", "150")
            self.assertEqual({d.pk for d in response.context["dettes"]}, {cas["ouverte"].pk, cas["soldee"].pk})

    def test_fiches_inactives_consultables(self):
        for cas in self.cas:
            cas["fiche"].actif = False
            cas["fiche"].save(update_fields=["actif"])
            self.verifier_totaux(self.reponse(cas), "180", "110", "70")

    def test_consultation_sans_abonnement(self):
        Abonnement.objects.filter(proprietaire=self.proprietaire).delete()
        for cas in self.cas:
            self.verifier_totaux(self.reponse(cas), "180", "110", "70")

    def test_get_ne_modifie_aucune_donnee_metier(self):
        modeles = (Client, Fournisseur, Dette, DetteFournisseur, Paiement, ReglementFournisseur)
        avant = {m: list(m.objects.order_by("pk").values()) for m in modeles}
        for cas in self.cas:
            self.assertEqual(self.reponse(cas).status_code, 200)
        for modele in modeles:
            self.assertEqual(list(modele.objects.order_by("pk").values()), avant[modele])

    def test_preuve_connexion_obligatoire(self):
        session = self.client.session
        session.pop(PREUVE_CONNEXION, None)
        session.save()
        for cas in self.cas:
            self.assertEqual(self.reponse(cas).status_code, 403)

    def test_post_refuse_et_anonyme_redirige(self):
        for cas in self.cas:
            url = reverse(cas["route"], args=[cas["fiche"].pk])
            self.assertEqual(self.client.post(url).status_code, 405)
        self.client.logout()
        for cas in self.cas:
            self.assertEqual(self.reponse(cas).status_code, 302)
