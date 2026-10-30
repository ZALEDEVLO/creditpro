from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.http import Http404
from django.test import Client as HTTPClient, TestCase
from django.urls import reverse
from django.utils import timezone

from credit.models import (
    Abonnement, Client, Dette, OffreAbonnement, Paiement,
    Proprietaire, StatutPaiement, TypeOffreAbonnement,
)
from credit.paiement_services import annuler_encaissement, comptabiliser_dette
from credit.views import PREUVE_CONNEXION


class DetteComptabilisationTests(TestCase):
    def setUp(self):
        maintenant = timezone.now()
        self.utilisateur = get_user_model().objects.create_user(
            username="comptabilisation_test", password=None,
        )
        self.proprietaire = Proprietaire.objects.create(
            utilisateur=self.utilisateur, nom="Espace test",
            email="comptabilisation@example.com", email_verifie_le=maintenant,
        )
        self.fiche = Client.objects.create(
            proprietaire=self.proprietaire, nom="Client test", telephone="770000001",
        )
        self.dette = Dette.objects.create(client=self.fiche, montant=Decimal("1000"))
        offre = OffreAbonnement.objects.create(
            code="comptabilisation-mensuelle", nom="Mensuelle",
            type_offre=TypeOffreAbonnement.MENSUELLE, prix=Decimal("3000"),
        )
        self.abonnement = Abonnement.objects.create(
            proprietaire=self.proprietaire, offre=offre,
            nom_offre_applique=offre.nom, type_offre_applique=offre.type_offre,
            prix_applique=offre.prix,
            debut_le=maintenant - timedelta(days=1),
            echeance_le=maintenant + timedelta(days=20),
            fin_grace_le=maintenant + timedelta(days=23),
        )
        self._connecter(self.client)
        self.url = reverse("credit:dette_comptabiliser", args=[self.dette.pk])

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
        return Paiement.objects.create(
            dette=self.dette, montant=Decimal(montant),
            date_paiement=timezone.localdate(), statut=StatutPaiement.VALIDE,
        )

    def _comptabiliser(self):
        return comptabiliser_dette(
            proprietaire_id=self.proprietaire.pk, dette_id=self.dette.pk,
        )

    def test_get_ne_modifie_pas_la_dette(self):
        self._payer()
        response = self.client.get(self.url)
        self.assertContains(response, "Confirmer la comptabilisation")
        self.dette.refresh_from_db()
        self.assertIsNone(self.dette.comptabilisee_le)

    def test_post_classe_sans_modifier_les_montants(self):
        paiement = self._payer()
        avant = Paiement.objects.values().get(pk=paiement.pk)
        response = self.client.post(self.url, {"confirmer": "oui"})
        self.assertRedirects(response, reverse("credit:dette_liste"))
        self.dette.refresh_from_db()
        self.assertIsNotNone(self.dette.comptabilisee_le)
        self.assertEqual(self.dette.montant, Decimal("1000"))
        self.assertEqual(self.dette.solde, Decimal("0"))
        self.assertEqual(Paiement.objects.count(), 1)
        self.assertEqual(Paiement.objects.values().get(pk=paiement.pk), avant)

    def test_non_soldee_refusee(self):
        self._payer("500")
        self.assertEqual(self.client.post(self.url, {"confirmer": "oui"}).status_code, 400)
        with self.assertRaises(ValidationError):
            self._comptabiliser()
        self.dette.refresh_from_db()
        self.assertIsNone(self.dette.comptabilisee_le)

    def test_trop_percu_refuse(self):
        self._payer("1001")
        with self.assertRaises(ValidationError):
            self._comptabiliser()

    def test_repetition_conserve_la_premiere_date(self):
        self._payer()
        premiere = self._comptabiliser().comptabilisee_le
        self.assertEqual(self._comptabiliser().comptabilisee_le, premiere)
        self.assertEqual(self.client.post(self.url, {"confirmer": "oui"}).status_code, 302)
        self.dette.refresh_from_db()
        self.assertEqual(self.dette.comptabilisee_le, premiere)

    def test_confirmation_obligatoire(self):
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
        utilisateur = get_user_model().objects.create_user(username="comptabilisation_autre")
        autre = Proprietaire.objects.create(utilisateur=utilisateur, nom="Autre")
        fiche = Client.objects.create(proprietaire=autre, nom="Autre", telephone="770000002")
        dette = Dette.objects.create(client=fiche, montant=Decimal("1000"))
        url = reverse("credit:dette_comptabiliser", args=[dette.pk])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url, {"confirmer": "oui"}).status_code, 404)
        with self.assertRaises(Http404):
            comptabiliser_dette(proprietaire_id=self.proprietaire.pk, dette_id=dette.pk)

    def test_abonnement_expire_refuse_ecriture(self):
        self._payer()
        maintenant = timezone.now()
        self.abonnement.debut_le = maintenant - timedelta(days=40)
        self.abonnement.echeance_le = maintenant - timedelta(days=10)
        self.abonnement.fin_grace_le = maintenant - timedelta(days=7)
        self.abonnement.save()
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post(self.url, {"confirmer": "oui"}).status_code, 403)
        with self.assertRaises(ValidationError):
            self._comptabiliser()

    def test_preuve_connexion_obligatoire(self):
        self._payer()
        session = self.client.session
        session.pop(PREUVE_CONNEXION, None)
        session.save()
        self.assertEqual(self.client.post(self.url, {"confirmer": "oui"}).status_code, 403)

    def test_methodes_non_prevues_refusees(self):
        self.assertEqual(self.client.put(self.url).status_code, 405)

    def test_anonyme_redirige(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def test_separation_listes_et_consultation_historique(self):
        self._payer()
        self._comptabiliser()
        courantes = self.client.get(reverse("credit:dette_liste"))
        self.assertEqual(list(courantes.context["page_obj"]), [])
        archives = self.client.get(reverse("credit:dette_liste"), {"vue": "comptabilisees", "q": self.dette.numero})
        self.assertEqual([d.pk for d in archives.context["page_obj"]], [self.dette.pk])
        self.assertEqual(self.client.get(reverse("credit:dette_detail", args=[self.dette.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("credit:client_detail", args=[self.fiche.pk])).status_code, 200)

    def test_liste_deroulante_deux_actions(self):
        response = self.client.get(reverse("credit:dette_liste"))
        self.assertContains(response, 'class="dettes-action-select"')
        self.assertContains(response, "Comptabiliser")
        self.assertContains(response, "disabled")
        self._payer()
        response = self.client.get(reverse("credit:dette_liste"))
        self.assertContains(response, 'value="' + self.url + '"')

    def test_annulation_reouvre_la_dette(self):
        paiement = self._payer()
        self._comptabiliser()
        annuler_encaissement(
            proprietaire_id=self.proprietaire.pk, paiement_id=paiement.pk,
            motif_annulation="Erreur de saisie",
        )
        self.dette.refresh_from_db()
        self.assertIsNone(self.dette.comptabilisee_le)
        self.assertEqual(self.dette.solde, Decimal("1000"))
        courantes = self.client.get(reverse("credit:dette_liste"))
        self.assertEqual([d.pk for d in courantes.context["page_obj"]], [self.dette.pk])
        with self.assertRaises(ValidationError):
            self._comptabiliser()

    def test_annulation_invalide_ne_declasse_pas(self):
        paiement = self._payer()
        premiere = self._comptabiliser().comptabilisee_le
        with self.assertRaises(ValidationError):
            annuler_encaissement(
                proprietaire_id=self.proprietaire.pk, paiement_id=paiement.pk,
                motif_annulation="",
            )
        self.dette.refresh_from_db()
        self.assertEqual(self.dette.comptabilisee_le, premiere)

    def test_client_inactif_peut_etre_classe(self):
        self._payer()
        self.fiche.actif = False
        self.fiche.save(update_fields=["actif"])
        self.assertIsNotNone(self._comptabiliser().comptabilisee_le)
