from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.http import Http404
from django.test import Client as HTTPClient, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from credit.dette_forms import DetteClientForm
from credit.dette_fournisseur_forms import DetteFournisseurForm
from credit.echeance_services import contexte_echeances, filtrer_echeance, modifier_echeance
from credit.models import Client, Dette, DetteFournisseur, Fournisseur, Paiement, Proprietaire, ReglementFournisseur, StatutPaiement, Abonnement
from credit.tests.abonnement_fixtures import preparer_abonnements_mouvements
from credit.views import PREUVE_CONNEXION


@override_settings(USE_TZ=True, TIME_ZONE="Africa/Dakar")
class EcheancesDettesTests(TestCase):
    def setUp(self):
        self.jour = timezone.localdate()
        self.utilisateur = get_user_model().objects.create_user(username="echeances_test", password=None)
        self.proprietaire = Proprietaire.objects.create(
            utilisateur=self.utilisateur, nom="Espace test", email="echeances@example.com", email_verifie_le=timezone.now(),
        )
        preparer_abonnements_mouvements(self.proprietaire)
        self._connecter(self.client)
        self.cas = []
        for role, fiche_modele, modele, mouvement, formulaire, route in (
            ("client", Client, Dette, Paiement, DetteClientForm, "dette"),
            ("fournisseur", Fournisseur, DetteFournisseur, ReglementFournisseur, DetteFournisseurForm, "dette_fournisseur"),
        ):
            fiche = fiche_modele.objects.create(proprietaire=self.proprietaire, nom=role, telephone="770000001")
            cas = dict(role=role, fiche_modele=fiche_modele, modele=modele, mouvement=mouvement, fiche=fiche, form=formulaire, route=route)
            cas["retard"] = self._dette(cas, "100", self.jour - timedelta(days=1), "30")
            cas["aujourdhui"] = self._dette(cas, "80", self.jour, "20")
            cas["sept"] = self._dette(cas, "50", self.jour + timedelta(days=7), "10")
            cas["huit"] = self._dette(cas, "25", self.jour + timedelta(days=8))
            cas["sans"] = self._dette(cas, "60", None)
            cas["soldee"] = self._dette(cas, "20", self.jour - timedelta(days=2), "20")
            cas["excedent"] = self._dette(cas, "10", self.jour - timedelta(days=2), "11")
            cas["archivee"] = self._dette(cas, "200", self.jour - timedelta(days=3), "200")
            cas["archivee"].comptabilisee_le = timezone.now()
            cas["archivee"].save(update_fields=["comptabilisee_le"])
            self.cas.append(cas)

    def _connecter(self, navigateur):
        navigateur.force_login(self.utilisateur)
        session = navigateur.session
        session[PREUVE_CONNEXION] = {
            "utilisateur_id": str(self.utilisateur.pk), "email": self.proprietaire.email,
            "email_verifie_le": self.proprietaire.email_verifie_le.isoformat(),
        }
        session.save()

    def _dette(self, cas, montant, echeance, paye=None):
        dette = cas["modele"].objects.create(
            **{cas["role"]: cas["fiche"]}, date=self.jour - timedelta(days=30),
            montant=Decimal(montant), date_echeance=echeance,
        )
        if paye:
            cas["mouvement"].objects.create(dette=dette, montant=Decimal(paye))
        return dette

    def _url(self, cas, dette=None):
        return reverse("credit:" + cas["route"] + "_echeance_modifier", args=[(dette or cas["sans"]).pk])

    def test_champ_facultatif_sans_date_automatique(self):
        for cas in self.cas:
            dette = cas["modele"].objects.create(**{cas["role"]: cas["fiche"]}, montant=Decimal("1"))
            self.assertIsNone(dette.date_echeance)
            self.assertEqual(dette.etat_echeance, "sans_echeance")

    def test_etats_echeance_sur_deux_circuits(self):
        attendus = {"retard": "retard", "aujourdhui": "aujourdhui", "sept": "a_venir", "huit": "a_venir", "sans": "sans_echeance", "soldee": "soldee", "excedent": "excedent", "archivee": "comptabilisee"}
        for cas in self.cas:
            for cle, etat in attendus.items():
                self.assertEqual(cas[cle].etat_echeance, etat)

    def test_filtrage_bornes_sans_double_compte(self):
        for cas in self.cas:
            qs = cas["modele"].objects.filter(**{cas["role"]: cas["fiche"]})
            for code, cles in (("retard", ["retard"]), ("aujourdhui", ["aujourdhui"]), ("sept_jours", ["sept"]), ("a_venir", ["sept", "huit"]), ("sans_echeance", ["sans"])):
                self.assertEqual({d.pk for d in filtrer_echeance(qs, code, self.jour)}, {cas[c].pk for c in cles})

    def test_montants_du_dashboard_sont_soldes_restants(self):
        donnees = contexte_echeances(self.proprietaire)
        self.assertEqual(donnees["date_reference"], self.jour)
        for bloc in donnees["blocs"]:
            self.assertEqual({i["code"]: i["montant"] for i in bloc["indicateurs"]}, {
                "retard": Decimal("70"), "aujourdhui": Decimal("60"),
                "sept_jours": Decimal("40"), "sans_echeance": Decimal("60"),
            })
            self.assertEqual(bloc["lignes"][0]["dette"].etat_echeance, "retard")
            self.assertLessEqual(len(bloc["lignes"]), 5)
            self.assertTrue(all(l["dette"].solde_echeance > 0 for l in bloc["lignes"]))

    def test_dashboard_exclut_autre_espace(self):
        utilisateur = get_user_model().objects.create_user(username="echeances_autre")
        autre = Proprietaire.objects.create(utilisateur=utilisateur, nom="Autre")
        for cas in self.cas:
            fiche = cas["fiche_modele"].objects.create(proprietaire=autre, nom="Etranger", telephone="770000002")
            cas["modele"].objects.create(**{cas["role"]: fiche}, montant=Decimal("999"), date_echeance=self.jour)
        for bloc in contexte_echeances(self.proprietaire)["blocs"]:
            self.assertEqual(next(i["montant"] for i in bloc["indicateurs"] if i["code"] == "aujourdhui"), Decimal("60"))

    def test_detttes_fiches_inactives_restent_a_traiter(self):
        for cas in self.cas:
            cas["fiche"].actif = False
            cas["fiche"].save(update_fields=["actif"])
        for bloc in contexte_echeances(self.proprietaire)["blocs"]:
            self.assertEqual(next(i["montant"] for i in bloc["indicateurs"] if i["code"] == "retard"), Decimal("70"))
            self.assertFalse(bloc["lignes"][0]["tiers"].actif)

    def test_mouvements_annules_non_deduits(self):
        for cas in self.cas:
            cas["mouvement"].objects.create(dette=cas["retard"], montant=Decimal("9"), statut=StatutPaiement.ANNULE, motif_annulation="Erreur", annule_le=timezone.now())
        for bloc in contexte_echeances(self.proprietaire)["blocs"]:
            self.assertEqual(next(i["montant"] for i in bloc["indicateurs"] if i["code"] == "retard"), Decimal("70"))

    def test_formulaire_creation_accepte_date_ou_vide(self):
        for cas in self.cas:
            for valeur in ("", (self.jour + timedelta(days=4)).isoformat()):
                form = cas["form"]({cas["role"]: cas["fiche"].pk, "date": self.jour.isoformat(), "montant": "500", "date_echeance": valeur}, proprietaire=self.proprietaire)
                self.assertTrue(form.is_valid(), form.errors)
                dette = form.save()
                self.assertEqual(dette.date_echeance, None if not valeur else self.jour + timedelta(days=4))

    def test_creation_par_vue_enregistre_echeance(self):
        for cas in self.cas:
            response = self.client.post(reverse("credit:" + cas["route"] + "_creer"), {
                cas["role"]: cas["fiche"].pk, "date": self.jour.isoformat(), "montant": "123",
                "date_echeance": (self.jour + timedelta(days=5)).isoformat(),
            })
            self.assertEqual(response.status_code, 302)
            self.assertEqual(cas["modele"].objects.get(montant=Decimal("123")).date_echeance, self.jour + timedelta(days=5))

    def test_date_invalide_refusee(self):
        for cas in self.cas:
            response = self.client.post(self._url(cas), {"date_echeance": "2026-02-31"})
            self.assertEqual(response.status_code, 400)
            cas["sans"].refresh_from_db()
            self.assertIsNone(cas["sans"].date_echeance)

    def test_get_modification_sans_ecriture(self):
        for cas in self.cas:
            avant = list(cas["modele"].objects.order_by("pk").values())
            self.assertEqual(self.client.get(self._url(cas)).status_code, 200)
            self.assertEqual(list(cas["modele"].objects.order_by("pk").values()), avant)

    def test_modification_date_ne_change_pas_montants(self):
        for cas in self.cas:
            dette = cas["retard"]
            avant = list(cas["mouvement"].objects.filter(dette=dette).values())
            response = self.client.post(self._url(cas, dette), {"date_echeance": (self.jour + timedelta(days=2)).isoformat(), "montant": "99999"})
            self.assertEqual(response.status_code, 302)
            dette.refresh_from_db()
            self.assertEqual(dette.montant, Decimal("100"))
            self.assertEqual(dette.solde, Decimal("70"))
            self.assertEqual(dette.date_echeance, self.jour + timedelta(days=2))
            self.assertEqual(list(cas["mouvement"].objects.filter(dette=dette).values()), avant)

    def test_effacement_explicite_possible_mais_champ_absent_refuse(self):
        for cas in self.cas:
            dette = cas["retard"]
            self.assertEqual(self.client.post(self._url(cas, dette), {}).status_code, 400)
            dette.refresh_from_db()
            self.assertIsNotNone(dette.date_echeance)
            self.assertEqual(self.client.post(self._url(cas, dette), {"date_echeance": ""}).status_code, 302)
            dette.refresh_from_db()
            self.assertIsNone(dette.date_echeance)

    def test_archivee_non_modifiable(self):
        for cas in self.cas:
            dette = cas["archivee"]
            avant = dette.date_echeance
            self.assertEqual(self.client.post(self._url(cas, dette), {"date_echeance": self.jour.isoformat()}).status_code, 400)
            dette.refresh_from_db()
            self.assertEqual(dette.date_echeance, avant)

    def test_autre_proprietaire_non_modifiable(self):
        utilisateur = get_user_model().objects.create_user(username="echeance_etranger")
        autre = Proprietaire.objects.create(utilisateur=utilisateur, nom="Autre")
        for cas in self.cas:
            fiche = cas["fiche_modele"].objects.create(proprietaire=autre, nom="Autre", telephone="770000003")
            dette = cas["modele"].objects.create(**{cas["role"]: fiche}, montant=Decimal("5"))
            self.assertEqual(self.client.get(self._url(cas, dette)).status_code, 404)
            self.assertEqual(self.client.post(self._url(cas, dette), {"date_echeance": self.jour.isoformat()}).status_code, 404)
            with self.assertRaises(Http404):
                modifier_echeance(proprietaire_id=self.proprietaire.pk, dette_id=dette.pk, circuit=cas["role"], date_echeance=self.jour)

    def test_csrf_obligatoire(self):
        navigateur = HTTPClient(enforce_csrf_checks=True)
        self._connecter(navigateur)
        for cas in self.cas:
            self.assertEqual(navigateur.post(self._url(cas), {"date_echeance": self.jour.isoformat()}).status_code, 403)

    def test_abonnement_requis_pour_modifier_pas_pour_consulter(self):
        Abonnement.objects.filter(proprietaire=self.proprietaire).delete()
        for cas in self.cas:
            self.assertEqual(self.client.get(self._url(cas)).status_code, 403)
            self.assertEqual(self.client.post(self._url(cas), {"date_echeance": ""}).status_code, 403)
            self.assertEqual(self.client.get(reverse("credit:" + cas["route"] + "_liste")).status_code, 200)
            with self.assertRaises(ValidationError):
                modifier_echeance(proprietaire_id=self.proprietaire.pk, dette_id=cas["sans"].pk, circuit=cas["role"], date_echeance=self.jour)
        response = self.client.get(reverse("credit:tableau_de_bord"))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, '>Régler</a>')

    def test_preuve_connexion_requise(self):
        session = self.client.session
        session.pop(PREUVE_CONNEXION, None)
        session.save()
        for cas in self.cas:
            self.assertEqual(self.client.get(self._url(cas)).status_code, 403)

    def test_filtre_et_affichage_liste(self):
        for cas in self.cas:
            response = self.client.get(reverse("credit:" + cas["route"] + "_liste"), {"echeance": "retard"})
            self.assertEqual([d.pk for d in response.context["page_obj"]], [cas["retard"].pk])
            self.assertContains(response, "En retard")
            self.assertContains(response, 'name="echeance"')

    def test_detail_et_fiche_affichent_echeance(self):
        for cas in self.cas:
            self.assertContains(self.client.get(reverse("credit:" + cas["route"] + "_detail", args=[cas["retard"].pk])), "Modifier l’échéance")
            self.assertContains(self.client.get(reverse("credit:" + cas["role"] + "_detail", args=[cas["fiche"].pk])), "Échéance")

    def test_dashboard_liens_actions_et_aucune_ecriture(self):
        avant = list(Dette.objects.order_by("pk").values())
        response = self.client.get(reverse("credit:tableau_de_bord"))
        self.assertContains(response, "Paiements fournisseurs à préparer")
        self.assertContains(response, "Encaissements à préparer")
        self.assertContains(response, '?echeance=retard')
        self.assertContains(response, reverse("credit:reglement_fournisseur_creer") + "?dette=")
        self.assertEqual(list(Dette.objects.order_by("pk").values()), avant)

    def test_anonyme_et_methode_non_autorisee(self):
        for cas in self.cas:
            self.assertEqual(self.client.put(self._url(cas)).status_code, 405)
        self.client.logout()
        for cas in self.cas:
            self.assertEqual(self.client.get(self._url(cas)).status_code, 302)
