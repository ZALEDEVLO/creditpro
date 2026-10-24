"""Traitement PayTech PRODUCTION simule ; aucune API ni transaction reelle."""
from datetime import timedelta
from decimal import Decimal
import hashlib
import hmac
from io import StringIO
import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.core.management import call_command, CommandError
from django.test import Client, TransactionTestCase, override_settings
from django.urls import path
from django.utils import timezone

from credit.models import (
    Abonnement, CommandeAbonnement, EvenementIPNAbonnement, NotificationAbonnement,
    OffreAbonnement, ParametresAbonnement, Proprietaire, TransactionAbonnement,
)
from credit.paytech_services import ErreurPayTech, lien_paiement
from credit.paytech_ipn_views import paytech_ipn
from credit.paytech_ipn_services import traiter_evenement_paytech
from credit.paytech_attribution_production_services import attribuer_periode_transaction_paytech
from credit.transaction_abonnement_services import preparer_transaction_abonnement

urlpatterns = [path("ipn/", paytech_ipn)]
CLE = "cle-factice-ipn"
SECRET = "secret-factice-ipn"
TOKEN = "token_factice_ipn_production"


@override_settings(
    DEBUG=False, ROOT_URLCONF=__name__, ALLOWED_HOSTS=["testserver"],
    PAYTECH_ENABLED=True, PAYTECH_ENV="prod", PAYTECH_PRODUCTION_CONFIRMED=True,
    PAYTECH_API_KEY=CLE, PAYTECH_API_SECRET=SECRET,
    PAYTECH_IPN_ENABLED=True, PAYTECH_TRAITEMENT_ENABLED=True, PAYTECH_ATTRIBUTION_ENABLED=True,
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
)
class TraitementPayTechTests(TransactionTestCase):
    def setUp(self):
        utilisateur = get_user_model().objects.create_user(username="traitement-paytech-test", password=None)
        self.proprietaire, _ = Proprietaire.objects.get_or_create(
            utilisateur=utilisateur, defaults={"nom": "Traitement PayTech"},
        )
        self.proprietaire.email = "traitement@example.com"
        self.proprietaire.email_verifie_le = timezone.now()
        self.proprietaire.actif = True
        self.proprietaire.save()
        ParametresAbonnement.objects.get_or_create(pk=1)
        offre = OffreAbonnement.objects.create(code="traitement-paytech", nom="Mensuelle", type_offre="mensuelle", prix=Decimal("3000"))
        self.paiement, _ = preparer_transaction_abonnement(
            proprietaire_id=self.proprietaire.pk, offre_code=offre.code, prestataire="paytech", environnement="production",
        )
        self.paiement.statut = "en_attente"
        self.paiement.reference_prestataire = TOKEN
        self.paiement.url_paiement = lien_paiement(TOKEN)
        self.paiement.facture_creee_le = timezone.now()
        self.paiement.save()
        self.resultat = {
            "token": TOKEN, "transaction_id": str(self.paiement.pk),
            "montant": Decimal("3000"), "montant_xof": Decimal("3000"),
            "etat_paytech": "success", "statut": "completed", "success": 1,
            "environnement_local": "production", "devise_locale": "XOF",
        }
        p = patch("credit.paytech_verification_services.consulter_facture_paytech", return_value=self.resultat)
        self.consulter = p.start()
        self.addCleanup(p.stop)
        p = patch("httpx.Client", side_effect=AssertionError("API reelle interdite"))
        p.start()
        self.addCleanup(p.stop)

    def donnees(self, **changements):
        message = "3000|" + str(self.paiement.pk) + "|" + CLE
        donnees = {
            "type_event": "sale_complete", "ref_command": str(self.paiement.pk),
            "item_price": "3000", "currency": "XOF", "env": "prod", "token": TOKEN,
            "hmac_compute": hmac.new(SECRET.encode(), message.encode(), hashlib.sha256).hexdigest(),
        }
        donnees.update(changements)
        return donnees

    def recevoir(self, **changements):
        return self.client.post("/ipn/", data=json.dumps(self.donnees(**changements)), content_type="application/json")

    def evenement(self):
        self.assertEqual(self.recevoir().status_code, 200)
        return EvenementIPNAbonnement.objects.filter(transaction=self.paiement).latest("recu_le")

    def traiter(self, evenement=None):
        return traiter_evenement_paytech(evenement_id=(evenement or self.evenement()).pk)

    def confirmer_localement(self):
        self.paiement.statut = "payee"
        self.paiement.paiement_confirme_le = timezone.now()
        self.paiement.statut_prestataire = "completed"
        self.paiement.dernier_code_prestataire = "1"
        self.paiement.montant_verifie = self.paiement.montant
        self.paiement.derniere_verification_reussie_le = timezone.now()
        self.paiement.save()

    def test_reception_journalise_sans_confirmation_ni_api(self):
        evenement = self.evenement()
        self.paiement.refresh_from_db()
        self.assertEqual(evenement.resultat, "a_traiter")
        self.assertIsNone(evenement.traite_le)
        self.assertEqual(self.paiement.statut, "en_attente")
        self.assertIsNone(self.paiement.abonnement_id)
        self.consulter.assert_not_called()

    def test_hmac_invalide_refuse(self):
        self.assertEqual(self.recevoir(hmac_compute="0" * 64).status_code, 403)
        self.assertEqual(EvenementIPNAbonnement.objects.count(), 0)

    def test_token_non_signe_est_rapproche(self):
        self.assertEqual(self.recevoir(token="autre_token_factice").status_code, 403)
        self.assertEqual(EvenementIPNAbonnement.objects.count(), 0)

    def test_mode_test_refuse(self):
        self.assertEqual(self.recevoir(env="test").status_code, 403)

    def test_get_refuse(self):
        self.assertEqual(self.client.get("/ipn/").status_code, 405)

    def test_ipn_exempte_csrf_mais_hmac_obligatoire(self):
        client = Client(enforce_csrf_checks=True)
        reponse = client.post("/ipn/", data=json.dumps(self.donnees()), content_type="application/json")
        self.assertEqual(reponse.status_code, 200)

    def test_json_duplique_refuse(self):
        reponse = self.client.post("/ipn/", data='{"type_event":"sale_complete","type_event":"sale_canceled"}', content_type="application/json")
        self.assertEqual(reponse.status_code, 400)

    def test_corps_volumineux_refuse(self):
        self.assertEqual(self.client.post("/ipn/", data="x" * 131073, content_type="application/json").status_code, 413)

    def test_doublon_en_attente_coalesce(self):
        self.recevoir()
        self.recevoir()
        self.assertEqual(EvenementIPNAbonnement.objects.count(), 1)

    def test_traitement_confirme_et_attribue(self):
        resultat = self.traiter()
        self.paiement.refresh_from_db()
        self.assertEqual(resultat["etat"], "traite")
        self.assertTrue(resultat["attribution"])
        self.assertEqual(self.paiement.statut, "payee")
        self.assertIsNotNone(self.paiement.abonnement_id)
        self.assertEqual(self.paiement.commande.abonnement_id, self.paiement.abonnement_id)
        self.assertEqual(Abonnement.objects.count(), 1)

    def test_type_event_ne_decide_pas_du_statut_financier(self):
        self.assertEqual(self.recevoir(type_event="sale_canceled").status_code, 200)
        evenement = EvenementIPNAbonnement.objects.get()
        self.assertEqual(evenement.statut_annonce, "cancelled")
        self.traiter(evenement)
        self.paiement.refresh_from_db()
        self.assertEqual(self.paiement.statut, "payee")
        self.assertEqual(Abonnement.objects.count(), 1)

    def test_meme_evenement_rejoue_sans_nouvelle_api(self):
        evenement = self.evenement()
        self.traiter(evenement)
        self.assertEqual(self.traiter(evenement)["etat"], "sans_effet")
        self.consulter.assert_called_once()
        self.assertEqual(Abonnement.objects.count(), 1)

    def test_nouvelle_reception_ne_double_pas_periode(self):
        self.traiter()
        periode = Abonnement.objects.get()
        dates = (periode.debut_le, periode.echeance_le, periode.fin_grace_le)
        evenement = self.evenement()
        TransactionAbonnement.objects.filter(pk=self.paiement.pk).update(derniere_verification_le=timezone.now() - timedelta(seconds=61))
        self.traiter(evenement)
        self.assertEqual(Abonnement.objects.count(), 1)
        periode.refresh_from_db()
        self.assertEqual((periode.debut_le, periode.echeance_le, periode.fin_grace_le), dates)
        self.assertEqual(NotificationAbonnement.objects.filter(type_notification="abonnement_attribue").count(), 1)

    def test_running_ne_confirme_pas(self):
        self.resultat.update(etat_paytech="running", statut="pending")
        self.assertEqual(self.traiter()["etat"], "differe")
        self.paiement.refresh_from_db()
        self.assertEqual(self.paiement.statut, "en_attente")
        self.assertEqual(Abonnement.objects.count(), 0)

    def test_erreur_reseau_journal_conserve(self):
        self.consulter.side_effect = ErreurPayTech("consultation_reseau_indisponible", creation_incertaine=False)
        evenement = self.evenement()
        self.assertEqual(self.traiter(evenement)["etat"], "a_verifier")
        evenement.refresh_from_db()
        self.assertEqual(evenement.resultat, "a_verifier")
        self.assertIsNotNone(evenement.traite_le)
        self.assertEqual(Abonnement.objects.count(), 0)

    def test_ipn_avant_enregistrement_token(self):
        self.paiement.reference_prestataire = None
        self.paiement.url_paiement = ""
        self.paiement.facture_creee_le = None
        self.paiement.statut = "creation_en_cours"
        self.paiement.save()
        evenement = self.evenement()
        self.assertEqual(self.traiter(evenement)["etat"], "differe")
        self.paiement.refresh_from_db()
        self.assertIsNone(self.paiement.reference_prestataire)
        self.consulter.assert_not_called()
        self.paiement.reference_prestataire = TOKEN
        self.paiement.url_paiement = lien_paiement(TOKEN)
        self.paiement.facture_creee_le = timezone.now()
        self.paiement.statut = "en_attente"
        self.paiement.save()
        self.assertEqual(self.traiter(evenement)["etat"], "traite")

    def test_compte_suspendu_garde_paiement_confirme(self):
        self.proprietaire.actif = False
        self.proprietaire.save(update_fields=["actif"])
        self.assertEqual(self.traiter()["etat"], "a_verifier")
        self.paiement.refresh_from_db()
        self.assertEqual(self.paiement.statut, "payee")
        self.assertTrue(self.paiement.a_verifier)
        self.assertIsNone(self.paiement.abonnement_id)

    @override_settings(PAYTECH_ATTRIBUTION_ENABLED=False)
    def test_attribution_desactivee_garde_evenement_en_file(self):
        evenement = self.evenement()
        self.assertEqual(self.traiter(evenement)["etat"], "differe")
        self.paiement.refresh_from_db()
        evenement.refresh_from_db()
        self.assertEqual(self.paiement.statut, "payee")
        self.assertEqual(evenement.resultat, "a_traiter")
        self.assertIsNone(self.paiement.abonnement_id)

    @override_settings(PAYTECH_IPN_ENABLED=False)
    def test_reception_desactivee(self):
        self.assertEqual(self.recevoir().status_code, 503)
        self.assertEqual(EvenementIPNAbonnement.objects.count(), 0)

    @override_settings(PAYTECH_PRODUCTION_CONFIRMED=False)
    def test_activation_production_non_confirmee(self):
        self.assertEqual(self.recevoir().status_code, 503)

    @override_settings(PAYTECH_ENV="test")
    def test_attribution_test_refusee_par_service_production(self):
        with self.assertRaises(ImproperlyConfigured):
            attribuer_periode_transaction_paytech(proprietaire_id=self.proprietaire.pk, transaction_id=self.paiement.pk)

    def test_verification_ancienne_refusee(self):
        self.confirmer_localement()
        self.paiement.derniere_verification_reussie_le = timezone.now() - timedelta(minutes=6)
        self.paiement.save()
        with self.assertRaises(ValidationError):
            attribuer_periode_transaction_paytech(proprietaire_id=self.proprietaire.pk, transaction_id=self.paiement.pk)
        self.assertEqual(Abonnement.objects.count(), 0)

    def test_montant_verifie_incorrect_refuse(self):
        self.confirmer_localement()
        self.paiement.montant_verifie = Decimal("103")
        self.paiement.save()
        with self.assertRaises(ValidationError):
            attribuer_periode_transaction_paytech(proprietaire_id=self.proprietaire.pk, transaction_id=self.paiement.pk)

    def test_pause_avant_nouvelle_consultation(self):
        evenement = self.evenement()
        self.paiement.derniere_verification_le = timezone.now()
        self.paiement.save(update_fields=["derniere_verification_le"])
        self.assertEqual(self.traiter(evenement)["etat"], "differe")
        self.consulter.assert_not_called()

    def test_commande_deja_servie_pas_deuxieme_periode(self):
        self.traiter()
        donnees = {nom: getattr(self.paiement, nom) for nom in (
            "proprietaire_id", "offre_id", "commande_id", "nom_offre_applique", "type_offre_applique", "montant", "devise", "environnement", "prestataire",
        )}
        autre = TransactionAbonnement.objects.create(
            **donnees, statut="payee", reference_prestataire="autre_token_factice",
            paiement_confirme_le=timezone.now(), derniere_verification_reussie_le=timezone.now(),
            statut_prestataire="completed", dernier_code_prestataire="1", montant_verifie=Decimal("3000"),
        )
        with self.assertRaises(ValidationError):
            attribuer_periode_transaction_paytech(proprietaire_id=self.proprietaire.pk, transaction_id=autre.pk)
        autre.refresh_from_db()
        self.assertEqual(autre.statut, "payee")
        self.assertTrue(autre.a_verifier)
        self.assertEqual(Abonnement.objects.count(), 1)

    def test_previsualisation_commande_sans_api(self):
        self.evenement()
        sortie = StringIO()
        call_command("traiter_ipn_paytech", stdout=sortie)
        self.consulter.assert_not_called()
        self.assertIn("LECTURE SEULE", sortie.getvalue())

    @override_settings(PAYTECH_TRAITEMENT_ENABLED=False)
    def test_commande_application_refusee_si_desactivee(self):
        with self.assertRaises(CommandError):
            call_command("traiter_ipn_paytech", appliquer=True, stdout=StringIO())
        self.consulter.assert_not_called()

    def test_commande_application_traite_file(self):
        self.evenement()
        call_command("traiter_ipn_paytech", appliquer=True, stdout=StringIO())
        self.paiement.refresh_from_db()
        self.assertIsNotNone(self.paiement.abonnement_id)
