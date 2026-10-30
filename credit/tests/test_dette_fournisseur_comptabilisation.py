from datetime import timedelta
from decimal import Decimal
from html.parser import HTMLParser

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.http import Http404
from django.test import Client as HTTPClient, TestCase
from django.urls import reverse
from django.utils import timezone

from credit.models import (
    Abonnement, Client, Dette, DetteFournisseur, Fournisseur,
    Paiement, Proprietaire, ReglementFournisseur, StatutPaiement,
)
from credit.reglement_fournisseur_services import (
    annuler_reglement_fournisseur, comptabiliser_dette_fournisseur,
)
from credit.tests.abonnement_fixtures import preparer_abonnements_mouvements
from credit.views import PREUVE_CONNEXION


class ActionsParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.options = []
        self.dans_select = False
        self.option = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "select" and "dettes-action-select" in attrs.get("class", "").split():
            self.dans_select = True
        if tag == "option" and self.dans_select:
            self.option = {"texte": "", "disabled": "disabled" in attrs}

    def handle_data(self, data):
        if self.option is not None:
            self.option["texte"] += data

    def handle_endtag(self, tag):
        if tag == "option" and self.option is not None:
            self.option["texte"] = self.option["texte"].strip()
            self.options.append(self.option)
            self.option = None
        if tag == "select":
            self.dans_select = False


class DetteFournisseurComptabilisationTests(TestCase):
    def setUp(self):
        self.utilisateur = get_user_model().objects.create_user(
            username="comptabilisation_fournisseur_test", password=None,
        )
        self.proprietaire = Proprietaire.objects.create(
            utilisateur=self.utilisateur, nom="Espace test",
            email="comptabilisation-fournisseur@example.com",
            email_verifie_le=timezone.now(),
        )
        preparer_abonnements_mouvements(self.proprietaire)
        self.fiche = Fournisseur.objects.create(
            proprietaire=self.proprietaire, nom="Fournisseur test", telephone="770000001",
        )
        self.dette = DetteFournisseur.objects.create(
            fournisseur=self.fiche, montant=Decimal("1000"),
        )
        self._connecter(self.client)
        self.url = reverse("credit:dette_fournisseur_comptabiliser", args=[self.dette.pk])
        self.liste = reverse("credit:dette_fournisseur_liste")

    def _connecter(self, navigateur):
        navigateur.force_login(self.utilisateur)
        session = navigateur.session
        session[PREUVE_CONNEXION] = {
            "utilisateur_id": str(self.utilisateur.pk),
            "email": self.proprietaire.email,
            "email_verifie_le": self.proprietaire.email_verifie_le.isoformat(),
        }
        session.save()

    def _payer(self, montant="1000"):
        return ReglementFournisseur.objects.create(
            dette=self.dette, montant=Decimal(montant),
            date_paiement=timezone.localdate(), statut=StatutPaiement.VALIDE,
        )

    def _classer(self):
        return comptabiliser_dette_fournisseur(
            proprietaire_id=self.proprietaire.pk, dette_id=self.dette.pk,
        )

    def test_get_sans_ecriture(self):
        self._payer()
        self.assertContains(self.client.get(self.url), "Confirmer la comptabilisation")
        self.dette.refresh_from_db()
        self.assertIsNone(self.dette.comptabilisee_le)

    def test_post_conserve_montants_et_reglements(self):
        reglement = self._payer()
        avant = ReglementFournisseur.objects.values().get(pk=reglement.pk)
        response = self.client.post(self.url, {"confirmer": "oui"})
        self.assertRedirects(response, self.liste)
        self.dette.refresh_from_db()
        self.assertIsNotNone(self.dette.comptabilisee_le)
        self.assertEqual(self.dette.montant, Decimal("1000"))
        self.assertEqual(self.dette.solde, Decimal("0"))
        self.assertEqual(ReglementFournisseur.objects.values().get(pk=reglement.pk), avant)
        self.assertEqual(ReglementFournisseur.objects.count(), 1)

    def test_non_soldee_et_trop_verse_refuses(self):
        for montant in ("500", "1001"):
            with self.subTest(montant=montant):
                reglement = self._payer(montant)
                self.assertEqual(self.client.post(self.url, {"confirmer": "oui"}).status_code, 400)
                with self.assertRaises(ValidationError):
                    self._classer()
                self.dette.refresh_from_db()
                self.assertIsNone(self.dette.comptabilisee_le)
                reglement.delete()

    def test_repetition_conserve_date(self):
        self._payer()
        date = self._classer().comptabilisee_le
        self.assertEqual(self._classer().comptabilisee_le, date)
        self.assertEqual(self.client.post(self.url, {"confirmer": "oui"}).status_code, 302)
        self.dette.refresh_from_db()
        self.assertEqual(self.dette.comptabilisee_le, date)

    def test_confirmation_explicite(self):
        self._payer()
        for donnees in ({}, {"confirmer": "non"}, {"confirmer": ["oui", "oui"]}):
            self.assertEqual(self.client.post(self.url, donnees).status_code, 400)
        self.dette.refresh_from_db()
        self.assertIsNone(self.dette.comptabilisee_le)

    def test_csrf_obligatoire(self):
        self._payer()
        navigateur = HTTPClient(enforce_csrf_checks=True)
        self._connecter(navigateur)
        self.assertEqual(navigateur.post(self.url, {"confirmer": "oui"}).status_code, 403)
        self.dette.refresh_from_db()
        self.assertIsNone(self.dette.comptabilisee_le)

    def test_autre_proprietaire_inaccessible(self):
        utilisateur = get_user_model().objects.create_user(username="comptabilisation_fournisseur_autre")
        autre = Proprietaire.objects.create(utilisateur=utilisateur, nom="Autre")
        fiche = Fournisseur.objects.create(proprietaire=autre, nom="Autre", telephone="770000002")
        dette = DetteFournisseur.objects.create(fournisseur=fiche, montant=Decimal("1000"))
        url = reverse("credit:dette_fournisseur_comptabiliser", args=[dette.pk])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url, {"confirmer": "oui"}).status_code, 404)
        with self.assertRaises(Http404):
            comptabiliser_dette_fournisseur(proprietaire_id=self.proprietaire.pk, dette_id=dette.pk)

    def test_abonnement_expire_refuse(self):
        self._payer()
        maintenant = timezone.now()
        Abonnement.objects.filter(proprietaire=self.proprietaire).update(
            debut_le=maintenant - timedelta(days=40),
            echeance_le=maintenant - timedelta(days=10),
            fin_grace_le=maintenant - timedelta(days=7),
        )
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post(self.url, {"confirmer": "oui"}).status_code, 403)
        with self.assertRaises(ValidationError):
            self._classer()
        self.assertEqual(self.client.get(self.liste, {"vue": "comptabilisees"}).status_code, 200)

    def test_preuve_obligatoire(self):
        self._payer()
        session = self.client.session
        session.pop(PREUVE_CONNEXION, None)
        session.save()
        self.assertEqual(self.client.post(self.url, {"confirmer": "oui"}).status_code, 403)

    def test_anonyme_et_methodes(self):
        self.assertEqual(self.client.put(self.url).status_code, 405)
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def test_separation_listes_recherche_et_detail(self):
        self._payer()
        self._classer()
        courantes = self.client.get(self.liste)
        self.assertEqual(list(courantes.context["page_obj"]), [])
        archives = self.client.get(self.liste, {"vue": "comptabilisees", "q": self.dette.numero})
        self.assertEqual([d.pk for d in archives.context["page_obj"]], [self.dette.pk])
        self.assertContains(archives, 'name="vue" value="comptabilisees"')
        self.assertEqual(self.client.get(reverse("credit:dette_fournisseur_detail", args=[self.dette.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("credit:fournisseur_detail", args=[self.fiche.pk])).status_code, 200)

    def test_liste_deux_actions_et_desactivation(self):
        def options():
            parseur = ActionsParser()
            parseur.feed(self.client.get(self.liste).content.decode())
            self.assertEqual([o["texte"] for o in parseur.options], ["Actions…", "Voir", "Comptabiliser"])
            return parseur.options
        self.assertTrue(options()[2]["disabled"])
        self._payer()
        self.assertFalse(options()[2]["disabled"])
        self._classer()
        parseur = ActionsParser()
        parseur.feed(self.client.get(self.liste, {"vue": "comptabilisees"}).content.decode())
        self.assertTrue(parseur.options[2]["disabled"])

    def test_annulation_reouvre_dette(self):
        reglement = self._payer()
        self._classer()
        annuler_reglement_fournisseur(
            proprietaire_id=self.proprietaire.pk, reglement_id=reglement.pk,
            motif_annulation="Erreur de saisie",
        )
        self.dette.refresh_from_db()
        self.assertIsNone(self.dette.comptabilisee_le)
        self.assertEqual(self.dette.solde, Decimal("1000"))
        courantes = self.client.get(self.liste)
        self.assertEqual([d.pk for d in courantes.context["page_obj"]], [self.dette.pk])
        reglement.refresh_from_db()
        self.assertEqual(reglement.statut, StatutPaiement.ANNULE)
        self.assertEqual(ReglementFournisseur.objects.count(), 1)

    def test_annulation_invalide_preserve_classement(self):
        reglement = self._payer()
        date = self._classer().comptabilisee_le
        with self.assertRaises(ValidationError):
            annuler_reglement_fournisseur(
                proprietaire_id=self.proprietaire.pk, reglement_id=reglement.pk,
                motif_annulation="",
            )
        self.dette.refresh_from_db()
        self.assertEqual(self.dette.comptabilisee_le, date)

    def test_fournisseur_inactif_peut_etre_classe(self):
        self._payer()
        self.fiche.actif = False
        self.fiche.save(update_fields=["actif"])
        self.assertIsNotNone(self._classer().comptabilisee_le)

    def test_classement_client_independant(self):
        fiche = Client.objects.create(proprietaire=self.proprietaire, nom="Client", telephone="770000003")
        date = timezone.now()
        dette_client = Dette.objects.create(client=fiche, montant=Decimal("700"), comptabilisee_le=date)
        paiement = Paiement.objects.create(dette=dette_client, montant=Decimal("700"))
        avant = Paiement.objects.values().get(pk=paiement.pk)
        reglement = self._payer()
        self._classer()
        annuler_reglement_fournisseur(
            proprietaire_id=self.proprietaire.pk, reglement_id=reglement.pk,
            motif_annulation="Correction fournisseur",
        )
        dette_client.refresh_from_db()
        self.assertEqual(dette_client.comptabilisee_le, date)
        self.assertEqual(dette_client.solde, Decimal("0"))
        self.assertEqual(Paiement.objects.values().get(pk=paiement.pk), avant)

    def test_pagination_archives_conserve_vue(self):
        maintenant = timezone.now()
        for i in range(21):
            DetteFournisseur.objects.create(
                fournisseur=self.fiche, montant=Decimal("1"),
                comptabilisee_le=maintenant, description="Archive pagination",
            )
        response = self.client.get(self.liste, {"vue": "comptabilisees", "q": "Archive pagination"})
        self.assertContains(response, "&amp;vue=comptabilisees")
        self.assertEqual(response.context["page_obj"].paginator.count, 21)
