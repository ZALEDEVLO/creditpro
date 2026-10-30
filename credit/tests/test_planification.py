import re
import uuid
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.http import Http404
from django.test import Client as HTTPClient, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from credit.models import Abonnement, AffectationPrevision, Client, Dette, DetteFournisseur, Fournisseur, Paiement, PrevisionVersement, Proprietaire, ReglementFournisseur
from credit.planification_services import annuler_prevision, contexte_planning_tableau, creer_prevision, enrichir_previsions, enregistrer_mouvement_prevu, modifier_prevision, reporter_prevision
from credit.tests.abonnement_fixtures import preparer_abonnements_mouvements
from credit.views import PREUVE_CONNEXION


@override_settings(USE_TZ=True, TIME_ZONE="Africa/Dakar")
class PlanificationTests(TestCase):
    def setUp(self):
        self.jour = timezone.localdate()
        self.user = get_user_model().objects.create_user(username="planning_principal", password=None)
        self.owner = Proprietaire.objects.create(utilisateur=self.user, nom="Principal", email="planning@example.com", email_verifie_le=timezone.now())
        self.other_user = get_user_model().objects.create_user(username="planning_autre", password=None)
        self.other = Proprietaire.objects.create(utilisateur=self.other_user, nom="Autre", email="other-planning@example.com", email_verifie_le=timezone.now())
        preparer_abonnements_mouvements(self.owner, self.other)
        self.cas = []
        for role, fiche_model, debt_model, movement_model in (("client", Client, Dette, Paiement), ("fournisseur", Fournisseur, DetteFournisseur, ReglementFournisseur)):
            fiche = fiche_model.objects.create(proprietaire=self.owner, nom=role, telephone="770000001")
            other_fiche = fiche_model.objects.create(proprietaire=self.other, nom="Autre", telephone="770000002")
            debt = debt_model.objects.create(**{role: fiche}, montant=Decimal("100"), date_echeance=self.jour)
            other_debt = debt_model.objects.create(**{role: other_fiche}, montant=Decimal("100"))
            self.cas.append(dict(role=role, fiche=fiche, debt=debt, other_debt=other_debt, movement=movement_model))
        self.connecter(self.client)

    def connecter(self, client):
        client.force_login(self.user)
        session = client.session
        session[PREUVE_CONNEXION] = {"utilisateur_id": str(self.user.pk), "email": self.owner.email, "email_verifie_le": self.owner.email_verifie_le.isoformat()}
        session.save()

    def creer(self, cas, **options):
        args = dict(proprietaire_id=self.owner.pk, circuit=cas["role"], dette_id=cas["debt"].pk, montant_prevu=Decimal("60"), date_prevue=self.jour, mode_envisage="mobile_money", note="Note")
        args.update(options)
        return creer_prevision(**args)

    def payer(self, p, **options):
        args = dict(proprietaire_id=self.owner.pk, prevision_id=p.pk, cle_validation=uuid.uuid4(), montant=Decimal("20"), date_paiement=self.jour, mode_paiement="especes")
        args.update(options)
        return enregistrer_mouvement_prevu(**args)

    def modifier(self, p, **options):
        args = dict(proprietaire_id=self.owner.pk, prevision_id=p.pk, montant_prevu=p.montant_prevu, date_prevue=p.date_prevue, mode_envisage=p.mode_envisage, note=p.note)
        args.update(options)
        return modifier_prevision(**args)

    def etat(self, p):
        return enrichir_previsions(PrevisionVersement.objects.filter(pk=p.pk))[0]

    def jeton(self, reponse):
        self.assertEqual(reponse.status_code, 200)
        m = re.search(r'name="jeton_planification" value="([^"]+)"', reponse.content.decode())
        self.assertIsNotNone(m)
        return m[1]

    def test_creation_ne_change_ni_dette_ni_mouvement(self):
        for cas in self.cas:
            avant = list(type(cas["debt"]).objects.values())
            p = self.creer(cas)
            self.assertEqual(p.reste_prevu, Decimal("60"))
            self.assertEqual(list(type(cas["debt"]).objects.values()), avant)
            self.assertEqual(cas["movement"].objects.count(), 0)
            self.assertEqual(p.historique[0]["action"], "Création")

    def test_cumul_egal_solde_accepte_et_depassement_refuse(self):
        for cas in self.cas:
            self.creer(cas)
            self.creer(cas, montant_prevu=Decimal("40"))
            with self.assertRaises(ValidationError):
                self.creer(cas, montant_prevu=Decimal("1"))

    def test_montants_invalides(self):
        for cas in self.cas:
            for montant in ("0", "-1", "1.5", "abc", None, "NaN", "Infinity", "100000000000000"):
                with self.subTest(role=cas["role"], montant=montant):
                    with self.assertRaises(ValidationError):
                        self.creer(cas, montant_prevu=montant)
        self.assertEqual(PrevisionVersement.objects.count(), 0)

    def test_dates_modes_notes_invalides(self):
        for cas in self.cas:
            for options in ({"date_prevue": "2026-02-31"}, {"date_prevue": None}, {"mode_envisage": "inconnu"}, {"note": "x" * 2001}):
                with self.assertRaises(ValidationError):
                    self.creer(cas, **options)

    def test_creation_autre_espace_refusee(self):
        for cas in self.cas:
            with self.assertRaises(Http404):
                self.creer(cas, dette_id=cas["other_debt"].pk)

    def test_creation_idempotente(self):
        for cas in self.cas:
            cle = uuid.uuid4()
            a = self.creer(cas, cle_creation=cle)
            b = self.creer(cas, cle_creation=cle)
            self.assertEqual(a.pk, b.pk)
        self.assertEqual(PrevisionVersement.objects.count(), 2)

    def test_modification_historisee_sans_changer_echeance(self):
        for cas in self.cas:
            p = self.creer(cas)
            p = self.modifier(p, montant_prevu=Decimal("50"), date_prevue=self.jour + timedelta(days=3))
            cas["debt"].refresh_from_db()
            self.assertEqual(cas["debt"].date_echeance, self.jour)
            self.assertEqual(cas["debt"].solde, Decimal("100"))
            self.assertEqual(p.historique[-1]["action"], "Modification")

    def test_modification_depassement_refusee(self):
        for cas in self.cas:
            p = self.creer(cas)
            self.creer(cas, montant_prevu=Decimal("40"))
            with self.assertRaises(ValidationError):
                self.modifier(p, montant_prevu=Decimal("61"))

    def test_report_historise_sans_changer_dette(self):
        for cas in self.cas:
            p = self.creer(cas)
            p = reporter_prevision(proprietaire_id=self.owner.pk, prevision_id=p.pk, date_prevue=self.jour + timedelta(days=7))
            self.assertEqual(p.historique[-1]["ancienne_date"], self.jour.isoformat())
            cas["debt"].refresh_from_db()
            self.assertEqual(cas["debt"].date_echeance, self.jour)

    def test_report_anterieur_refuse(self):
        for cas in self.cas:
            p = self.creer(cas)
            for date in (self.jour, self.jour - timedelta(days=1)):
                with self.assertRaises(ValidationError):
                    reporter_prevision(proprietaire_id=self.owner.pk, prevision_id=p.pk, date_prevue=date)

    def test_annulation_libere_budget_sans_effacer(self):
        for cas in self.cas:
            p = self.creer(cas)
            annuler_prevision(proprietaire_id=self.owner.pk, prevision_id=p.pk, motif="Changement")
            self.creer(cas, montant_prevu=Decimal("100"))
            p.refresh_from_db()
            self.assertIsNotNone(p.annule_le)
            self.assertEqual(self.etat(p).etat_ui, "Annulée")
            self.assertEqual(cas["movement"].objects.count(), 0)

    def test_annulation_partielle_preserve_mouvement(self):
        for cas in self.cas:
            p = self.creer(cas)
            m = self.payer(p)
            annuler_prevision(proprietaire_id=self.owner.pk, prevision_id=p.pk, motif="Reste annulé")
            m.refresh_from_db()
            self.assertEqual(m.statut, "valide")
            self.assertEqual(cas["debt"].solde, Decimal("80"))

    def test_annulation_idempotente_et_motif_conserve(self):
        for cas in self.cas:
            p = self.creer(cas)
            a = annuler_prevision(proprietaire_id=self.owner.pk, prevision_id=p.pk, motif="Premier motif")
            b = annuler_prevision(proprietaire_id=self.owner.pk, prevision_id=p.pk, motif="Autre motif")
            self.assertEqual(a.annule_le, b.annule_le)
            self.assertEqual(b.motif_annulation, "Premier motif")

    def test_motif_annulation_obligatoire(self):
        for cas in self.cas:
            p = self.creer(cas)
            for motif in (None, "", "ab", "x" * 2001):
                with self.assertRaises(ValidationError):
                    annuler_prevision(proprietaire_id=self.owner.pk, prevision_id=p.pk, motif=motif)

    def test_plusieurs_versements_partiels_realisent_prevision(self):
        for cas in self.cas:
            p = self.creer(cas)
            self.payer(p)
            self.assertEqual(self.etat(p).etat_ui, "Partielle")
            self.payer(p, montant=Decimal("40"))
            self.assertEqual(self.etat(p).etat_ui, "Réalisée")
            self.assertEqual(cas["debt"].solde, Decimal("40"))
            self.assertEqual(AffectationPrevision.objects.filter(prevision=p).count(), 2)

    def test_mouvement_superieur_prevision_refuse(self):
        for cas in self.cas:
            p = self.creer(cas)
            with self.assertRaises(ValidationError):
                self.payer(p, montant=Decimal("61"))
            self.assertEqual(cas["movement"].objects.count(), 0)

    def test_validation_idempotente(self):
        for cas in self.cas:
            p = self.creer(cas)
            cle = uuid.uuid4()
            a = self.payer(p, cle_validation=cle, montant=Decimal("60"))
            b = self.payer(p, cle_validation=cle, montant=Decimal("60"))
            self.assertEqual(a.pk, b.pk)
            self.assertEqual(cas["movement"].objects.count(), 1)

    def test_validation_annulee_ou_realisee_refusee(self):
        for cas in self.cas:
            p = self.creer(cas)
            annuler_prevision(proprietaire_id=self.owner.pk, prevision_id=p.pk, motif="Annuler")
            with self.assertRaises(ValidationError):
                self.payer(p)
            p2 = self.creer(cas)
            self.payer(p2, montant=Decimal("60"))
            with self.assertRaises(ValidationError):
                self.payer(p2)

    def test_annulation_mouvement_reouvre_prevision_et_dette_archivee(self):
        for cas in self.cas:
            p = self.creer(cas, montant_prevu=Decimal("100"))
            m = self.payer(p, montant=Decimal("100"))
            if cas["role"] == "client":
                from credit.paiement_services import annuler_encaissement, comptabiliser_dette
                comptabiliser_dette(proprietaire_id=self.owner.pk, dette_id=cas["debt"].pk)
                annuler_encaissement(proprietaire_id=self.owner.pk, paiement_id=m.pk, motif_annulation="Erreur de saisie")
            else:
                from credit.reglement_fournisseur_services import annuler_reglement_fournisseur, comptabiliser_dette_fournisseur
                comptabiliser_dette_fournisseur(proprietaire_id=self.owner.pk, dette_id=cas["debt"].pk)
                annuler_reglement_fournisseur(proprietaire_id=self.owner.pk, reglement_id=m.pk, motif_annulation="Erreur de saisie")
            cas["debt"].refresh_from_db()
            self.assertIsNone(cas["debt"].comptabilisee_le)
            self.assertEqual(p.montant_realise, Decimal("0"))
            self.assertEqual(p.reste_prevu, Decimal("100"))
            self.assertTrue(self.etat(p).validable)

    def test_reduction_sous_realise_refusee(self):
        for cas in self.cas:
            p = self.creer(cas)
            self.payer(p)
            with self.assertRaises(ValidationError):
                self.modifier(p, montant_prevu=Decimal("19"))

    def test_mouvement_non_rattache_ne_realise_pas_la_prevision(self):
        for cas in self.cas:
            p = self.creer(cas)
            cas["movement"].objects.create(dette=cas["debt"], montant=Decimal("50"))
            enrichie = self.etat(p)
            self.assertEqual(enrichie.montant_realise, Decimal("0"))
            self.assertEqual(enrichie.etat_ui, "À revoir")
            self.assertFalse(enrichie.validable)
            with self.assertRaises(ValidationError):
                self.payer(p)
        for bloc in contexte_planning_tableau(self.owner):
            self.assertEqual(bloc["a_revoir"], 1)
            self.assertTrue(all(i["montant"] == 0 for i in bloc["indicateurs"]))

    def test_previsions_fiches_inactives_accessibles(self):
        for cas in self.cas:
            cas["fiche"].actif = False
            cas["fiche"].save(update_fields=["actif"])
            p = self.creer(cas)
            self.assertTrue(self.etat(p).validable)
            self.payer(p)

    def test_dette_soldee_ou_archivee_non_planifiable(self):
        for cas in self.cas:
            cas["movement"].objects.create(dette=cas["debt"], montant=Decimal("100"))
            with self.assertRaises(ValidationError):
                self.creer(cas)
            cas["debt"].comptabilisee_le = timezone.now()
            cas["debt"].save(update_fields=["comptabilisee_le"])
            with self.assertRaises(ValidationError):
                self.creer(cas)

    def test_abonnement_requis_services_et_consultation_preservee(self):
        previsions = [self.creer(c) for c in self.cas]
        Abonnement.objects.filter(proprietaire=self.owner).delete()
        for cas, p in zip(self.cas, previsions):
            with self.assertRaises(ValidationError):
                self.creer(cas)
            with self.assertRaises(ValidationError):
                self.modifier(p)
            with self.assertRaises(ValidationError):
                self.payer(p)
            response = self.client.get(reverse("credit:" + cas["role"] + "_detail", args=[cas["fiche"].pk]))
            self.assertContains(response, p.numero)
            self.assertNotContains(response, reverse("credit:prevision_mouvement", args=[p.pk]))

    def test_compte_inactif_refuse(self):
        self.user.is_active = False
        self.user.save(update_fields=["is_active"])
        for cas in self.cas:
            with self.assertRaises(ValidationError):
                self.creer(cas)

    def test_prevision_etrangere_refusee_toutes_actions(self):
        for cas in self.cas:
            p = self.creer(cas, proprietaire_id=self.other.pk, dette_id=cas["other_debt"].pk)
            with self.assertRaises(Http404):
                self.modifier(p)
            with self.assertRaises(Http404):
                self.payer(p)
            for route in ("prevision_modifier", "prevision_reporter", "prevision_annuler", "prevision_mouvement"):
                self.assertEqual(self.client.get(reverse("credit:" + route, args=[p.pk])).status_code, 404)

    def test_formulaire_perime_refuse(self):
        for cas in self.cas:
            p = self.creer(cas)
            version = p.modifie_le.isoformat()
            self.modifier(p, note="Changement")
            with self.assertRaises(ValidationError):
                self.modifier(p, version=version)
            with self.assertRaises(ValidationError):
                self.payer(p, version=version)

    def test_transaction_annule_mouvement_si_rattachement_echoue(self):
        for cas in self.cas:
            p = self.creer(cas)
            with patch("credit.planification_services.AffectationPrevision.full_clean", side_effect=ValidationError("Erreur test")):
                with self.assertRaises(ValidationError):
                    self.payer(p)
            self.assertEqual(cas["movement"].objects.count(), 0)
            self.assertEqual(cas["debt"].solde, Decimal("100"))

    def test_bornes_dates_dashboard_et_soldes_partiels(self):
        for cas in self.cas:
            self.creer(cas, montant_prevu=Decimal("10"), date_prevue=self.jour - timedelta(days=1))
            p = self.creer(cas, montant_prevu=Decimal("30"), date_prevue=self.jour)
            self.payer(p, montant=Decimal("10"))
            self.creer(cas, montant_prevu=Decimal("20"), date_prevue=self.jour + timedelta(days=7))
            self.creer(cas, montant_prevu=Decimal("10"), date_prevue=self.jour + timedelta(days=8))
        for bloc in contexte_planning_tableau(self.owner):
            self.assertEqual([i["montant"] for i in bloc["indicateurs"]], [Decimal("10"), Decimal("20"), Decimal("20")])

    def test_dashboard_separe_proprietaires(self):
        for cas in self.cas:
            self.creer(cas, proprietaire_id=self.other.pk, dette_id=cas["other_debt"].pk)
        for bloc in contexte_planning_tableau(self.owner):
            self.assertFalse(bloc["lignes"])
            self.assertTrue(all(i["montant"] == 0 for i in bloc["indicateurs"]))

    def test_get_formulaires_ne_modifie_aucune_donnee(self):
        for cas in self.cas:
            p = self.creer(cas)
            avant = list(PrevisionVersement.objects.order_by("pk").values())
            urls = [reverse("credit:prevision_creer", args=[cas["role"], cas["debt"].pk])]
            urls += [reverse("credit:" + r, args=[p.pk]) for r in ("prevision_modifier", "prevision_reporter", "prevision_annuler", "prevision_mouvement")]
            for url in urls:
                self.assertEqual(self.client.get(url).status_code, 200)
            self.assertEqual(list(PrevisionVersement.objects.order_by("pk").values()), avant)
            self.assertEqual(cas["movement"].objects.count(), 0)

    def test_post_creation_jeton_et_double_soumission(self):
        for cas in self.cas:
            url = reverse("credit:prevision_creer", args=[cas["role"], cas["debt"].pk])
            data = {"montant_prevu": "60", "date_prevue": self.jour.isoformat(), "mode_envisage": "", "note": ""}
            self.assertEqual(self.client.post(url, data).status_code, 400)
            data["jeton_planification"] = self.jeton(self.client.get(url))
            self.assertEqual(self.client.post(url, data).status_code, 302)
            self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(PrevisionVersement.objects.count(), 2)

    def test_post_mouvement_utilise_formulaire_existant_et_idempotence(self):
        for cas in self.cas:
            p = self.creer(cas)
            url = reverse("credit:prevision_mouvement", args=[p.pk])
            token = self.jeton(self.client.get(url))
            data = {"dette": cas["debt"].pk, "montant": "60", "date_paiement": self.jour.isoformat(), "mode_paiement": "especes", "reference": "", "note_interne": "", "jeton_planification": token}
            a = self.client.post(url, data)
            b = self.client.post(url, data)
            self.assertEqual(a.status_code, 302)
            self.assertEqual(b.status_code, 302)
            self.assertEqual(a["Location"], b["Location"])
            self.assertEqual(cas["movement"].objects.count(), 1)

    def test_changer_dette_dans_formulaire_mouvement_refuse(self):
        for cas in self.cas:
            p = self.creer(cas)
            url = reverse("credit:prevision_mouvement", args=[p.pk])
            data = {"dette": cas["other_debt"].pk, "montant": "20", "date_paiement": self.jour.isoformat(), "mode_paiement": "especes", "jeton_planification": self.jeton(self.client.get(url))}
            self.assertEqual(self.client.post(url, data).status_code, 400)
            self.assertEqual(cas["movement"].objects.count(), 0)

    def test_post_actions_et_confirmation_obligatoire(self):
        for cas in self.cas:
            p = self.creer(cas)
            url = reverse("credit:prevision_reporter", args=[p.pk])
            self.assertEqual(self.client.post(url, {"date_prevue": (self.jour + timedelta(days=3)).isoformat(), "jeton_planification": self.jeton(self.client.get(url))}).status_code, 302)
            p.refresh_from_db()
            self.assertEqual(p.date_prevue, self.jour + timedelta(days=3))
            url = reverse("credit:prevision_annuler", args=[p.pk])
            data = {"motif": "Changement", "jeton_planification": self.jeton(self.client.get(url))}
            self.assertEqual(self.client.post(url, data).status_code, 400)
            data["confirmer"] = "on"
            self.assertEqual(self.client.post(url, data).status_code, 302)

    def test_csrf_et_preuve_connexion_obligatoires(self):
        navigateur = HTTPClient(enforce_csrf_checks=True)
        self.connecter(navigateur)
        for cas in self.cas:
            p = self.creer(cas)
            self.assertEqual(navigateur.post(reverse("credit:prevision_annuler", args=[p.pk]), {"motif": "Test", "confirmer": "on"}).status_code, 403)
        session = self.client.session
        session.pop(PREUVE_CONNEXION, None)
        session.save()
        self.assertEqual(self.client.get(reverse("credit:prevision_modifier", args=[p.pk])).status_code, 403)

    def test_anonyme_et_methode_invalide(self):
        p = self.creer(self.cas[0])
        url = reverse("credit:prevision_modifier", args=[p.pk])
        self.assertEqual(self.client.put(url).status_code, 405)
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)

    def test_fiches_et_dashboard_affichent_planning_sans_notices_reintroduites(self):
        for cas in self.cas:
            p = self.creer(cas)
            response = self.client.get(reverse("credit:" + cas["role"] + "_detail", args=[cas["fiche"].pk]))
            self.assertContains(response, p.numero)
            self.assertContains(response, "Planifier")
            self.assertContains(response, 'id="planning"')
            self.assertNotContains(response, "Montants initiaux des dettes courantes non comptabilisées.")
        response = self.client.get(reverse("credit:tableau_de_bord"))
        self.assertContains(response, "Versements prévus")
        self.assertContains(response, "Échéances et priorités")
