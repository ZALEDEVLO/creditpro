from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from credit.models import Client, Dette, DetteFournisseur, Fournisseur, Paiement, Proprietaire, ReglementFournisseur
from credit.tests.abonnement_fixtures import preparer_abonnements_mouvements
from credit.views import PREUVE_CONNEXION


class ListesFichesActivesTests(TestCase):
    def setUp(self):
        self.utilisateur = get_user_model().objects.create_user(username="listes_actives", password=None)
        self.proprietaire = Proprietaire.objects.create(
            utilisateur=self.utilisateur, nom="Espace test", email="listes-actives@example.com",
            email_verifie_le=timezone.now(),
        )
        preparer_abonnements_mouvements(self.proprietaire)
        self.client.force_login(self.utilisateur)
        session = self.client.session
        session[PREUVE_CONNEXION] = {
            "utilisateur_id": str(self.utilisateur.pk), "email": self.proprietaire.email,
            "email_verifie_le": self.proprietaire.email_verifie_le.isoformat(),
        }
        session.save()
        self.cas = []
        for relation, modele, dette_modele, mouvement in (
            ("client", Client, Dette, Paiement),
            ("fournisseur", Fournisseur, DetteFournisseur, ReglementFournisseur),
        ):
            active = modele.objects.create(proprietaire=self.proprietaire, nom="Fiche active", telephone="770001111", actif=True)
            inactive = modele.objects.create(proprietaire=self.proprietaire, nom="Fiche inactive", telephone="770009999", actif=False)
            self.cas.append(dict(
                relation=relation, modele=modele, dette_modele=dette_modele, mouvement=mouvement,
                active=active, inactive=inactive, liste=reverse("credit:" + relation + "_liste"),
                suggestions=reverse("credit:" + relation + "_suggestions"),
            ))

    def test_listes_principales_actives_uniquement(self):
        for cas in self.cas:
            response = self.client.get(cas["liste"])
            self.assertEqual(response.status_code, 200)
            self.assertEqual([f.pk for f in response.context["page_obj"]], [cas["active"].pk])
            self.assertEqual(response.context["page_obj"].paginator.count, 1)
            self.assertNotContains(response, cas["inactive"].telephone)

    def test_anciens_filtres_ne_reintroduisent_pas_inactifs(self):
        for cas in self.cas:
            for statut in ("tous", "actifs", "inactifs", "inconnu"):
                with self.subTest(relation=cas["relation"], statut=statut):
                    response = self.client.get(cas["liste"], {"statut": statut})
                    self.assertEqual([f.pk for f in response.context["page_obj"]], [cas["active"].pk])

    def test_recherche_nom_et_telephone_inactifs_sans_resultat(self):
        for cas in self.cas:
            for q in (cas["inactive"].nom, cas["inactive"].telephone):
                response = self.client.get(cas["liste"], {"q": q, "statut": "tous"})
                self.assertEqual(list(response.context["page_obj"]), [])
            response = self.client.get(cas["liste"], {"q": cas["active"].telephone})
            self.assertEqual([f.pk for f in response.context["page_obj"]], [cas["active"].pk])

    def test_suggestions_actives_pour_tous_anciens_filtres(self):
        for cas in self.cas:
            for statut in ("tous", "actifs", "inactifs"):
                response = self.client.get(cas["suggestions"], {"q": "Fiche", "statut": statut})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json(), {"suggestions": [cas["active"].nom]})
            self.assertEqual(self.client.get(cas["suggestions"], {"q": "inactive"}).json(), {"suggestions": []})

    def test_filtre_statut_retire_du_formulaire(self):
        for cas in self.cas:
            response = self.client.get(cas["liste"])
            self.assertNotContains(response, 'name="statut"')
            # Interface allegee : verifier le filtre et les donnees, pas une phrase d'aide.
            self.assertEqual(response.status_code, 200)
            self.assertGreater(response.context["page_obj"].paginator.count, 0)
            self.assertFalse(response.context["page_obj"].paginator.object_list.filter(actif=False).exists())
            self.assertNotContains(response, "actifs uniquement")

    def test_pagination_compte_seulement_actifs(self):
        for cas in self.cas:
            for i in range(22):
                cas["modele"].objects.create(proprietaire=self.proprietaire, nom="Inactive " + str(i), telephone="770000000", actif=False)
            response = self.client.get(cas["liste"])
            self.assertEqual(response.context["page_obj"].paginator.count, 1)
            self.assertFalse(response.context["page_obj"].has_other_pages())

    def test_desactivation_retire_de_liste_sans_supprimer(self):
        for cas in self.cas:
            response = self.client.post(reverse("credit:" + cas["relation"] + "_desactiver", args=[cas["active"].pk]))
            self.assertEqual(response.status_code, 302)
            cas["active"].refresh_from_db()
            self.assertFalse(cas["active"].actif)
            self.assertEqual(list(self.client.get(cas["liste"]).context["page_obj"]), [])
            self.assertEqual(cas["modele"].objects.filter(proprietaire=self.proprietaire).count(), 2)

    def test_fiche_inactive_et_dette_restent_consultables(self):
        for cas in self.cas:
            dette = cas["dette_modele"].objects.create(**{cas["relation"]: cas["inactive"]}, montant=Decimal("100"))
            paiement = cas["mouvement"].objects.create(dette=dette, montant=Decimal("30"))
            response = self.client.get(reverse("credit:" + cas["relation"] + "_detail", args=[cas["inactive"].pk]))
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.context["reste_courant"], Decimal("70"))
            route_dette = "credit:dette_detail" if cas["relation"] == "client" else "credit:dette_fournisseur_detail"
            self.assertEqual(self.client.get(reverse(route_dette, args=[dette.pk])).status_code, 200)
            self.assertTrue(cas["mouvement"].objects.filter(pk=paiement.pk).exists())

    def test_autre_proprietaire_non_visible(self):
        utilisateur = get_user_model().objects.create_user(username="listes_actives_autre")
        autre = Proprietaire.objects.create(utilisateur=utilisateur, nom="Autre")
        for cas in self.cas:
            cas["modele"].objects.create(proprietaire=autre, nom="Fiche etrangere", telephone="770008888", actif=True)
            response = self.client.get(cas["liste"])
            self.assertEqual([f.pk for f in response.context["page_obj"]], [cas["active"].pk])
            self.assertEqual(self.client.get(cas["suggestions"], {"q": "etrangere"}).json(), {"suggestions": []})

    def test_reactivation_dans_les_donnees_reaffiche_la_fiche(self):
        for cas in self.cas:
            cas["inactive"].actif = True
            cas["inactive"].save(update_fields=["actif"])
            response = self.client.get(cas["liste"])
            self.assertEqual({f.pk for f in response.context["page_obj"]}, {cas["active"].pk, cas["inactive"].pk})

    def test_acces_authentifie_requis(self):
        session = self.client.session
        session.pop(PREUVE_CONNEXION, None)
        session.save()
        for cas in self.cas:
            self.assertEqual(self.client.get(cas["liste"]).status_code, 403)
            self.assertEqual(self.client.get(cas["suggestions"], {"q": "Fiche"}).status_code, 403)
