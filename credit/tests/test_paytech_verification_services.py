"""Verification PayTech simulee, jamais de paiement ni API reelle."""
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx
from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import connection, transaction
from django.test import SimpleTestCase, TransactionTestCase, override_settings
from django.utils import timezone

from credit import paytech_verification_services as services
from credit.models import (
    Abonnement, NotificationAbonnement, OffreAbonnement,
    ParametresAbonnement, Proprietaire, TransactionAbonnement,
)
from credit.paytech_services import ErreurPayTech, lien_paiement
from credit.transaction_abonnement_services import preparer_transaction_abonnement

CONFIG = dict(
    PAYTECH_ENABLED=True, PAYTECH_ENV="test", PAYTECH_PRODUCTION_CONFIRMED=False,
    PAYTECH_API_KEY="cle-factice-verification", PAYTECH_API_SECRET="secret-factice-verification",
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
)
REFERENCE = "11111111-1111-4111-8111-111111111111"
TOKEN = "token_factice_verification"


@override_settings(**CONFIG)
class ClientStatutPayTechTests(SimpleTestCase):
    def setUp(self):
        self.donnees = {"success": 1, "payment": {
            "token": TOKEN, "ref_command": REFERENCE, "state": "running",
            "item_price": 3000, "item_price_xof": 3000,
        }}
        self.connexion = SimpleNamespace(in_atomic_block=False, get_autocommit=Mock(return_value=True))
        p = patch.object(services, "connection", self.connexion)
        p.start()
        self.addCleanup(p.stop)
        p = patch.object(services.httpx, "Client")
        self.constructeur = p.start()
        self.addCleanup(p.stop)
        self.client = self.constructeur.return_value.__enter__.return_value
        self.reponse()

    def reponse(self, *, etat=None, http=200, contenu=None):
        if etat is not None:
            self.donnees["payment"]["state"] = etat
        self.client.request.return_value = httpx.Response(
            http, **({"content": contenu} if contenu is not None else {"json": self.donnees}),
        )

    def appeler(self):
        return services.consulter_facture_paytech(
            token=TOKEN, transaction_id=REFERENCE,
            montant_attendu=Decimal("3000"), environnement_attendu="test",
        )

    def refus(self, code):
        with self.assertRaises(ErreurPayTech) as erreur:
            self.appeler()
        self.assertEqual(erreur.exception.code, code)
        self.assertFalse(erreur.exception.creation_incertaine)

    def test_running_normalise_pending_et_get_authentifie(self):
        resultat = self.appeler()
        self.assertEqual(resultat["statut"], "pending")
        self.assertEqual(resultat["montant_xof"], Decimal("3000"))
        args, kwargs = self.client.request.call_args
        self.assertEqual(args, ("GET", "https://paytech.sn/api/payment/get-status"))
        self.assertEqual(kwargs["params"], {"token_payment": TOKEN})
        self.assertIn("API_SECRET", kwargs["headers"])
        self.client.request.assert_called_once()

    def test_success_normalise_completed(self):
        self.reponse(etat="success")
        self.assertEqual(self.appeler()["statut"], "completed")

    def test_absence_currency_env_non_inventee(self):
        resultat = self.appeler()
        self.assertNotIn("currency", resultat)
        self.assertNotIn("env", resultat)
        self.assertEqual(resultat["devise_locale"], "XOF")
        self.assertEqual(resultat["environnement_local"], "test")

    def test_absence_content_type_n_empeche_pas_json(self):
        self.reponse(contenu=b'{"success":1,"payment":{"token":"token_factice_verification","ref_command":"11111111-1111-4111-8111-111111111111","state":"running","item_price":3000,"item_price_xof":3000}}')
        self.assertEqual(self.appeler()["statut"], "pending")

    def test_token_different_refuse(self):
        self.donnees["payment"]["token"] = "autre"
        self.reponse()
        self.refus("token_non_correspondant")

    def test_reference_differente_refusee(self):
        self.donnees["payment"]["ref_command"] = "autre"
        self.reponse()
        self.refus("transaction_non_correspondante")

    def test_montant_different_refuse(self):
        self.donnees["payment"]["item_price"] = 103
        self.reponse()
        self.refus("montant_non_correspondant")

    def test_montant_xof_different_refuse(self):
        self.donnees["payment"]["item_price_xof"] = 103
        self.reponse()
        self.refus("montant_non_correspondant")

    def test_montant_booleen_refuse(self):
        self.donnees["payment"]["item_price"] = True
        self.reponse()
        self.refus("montant_prestataire_invalide")

    def test_statut_inconnu_refuse_sans_inventer_de_transition(self):
        self.reponse(etat="remboursement_non_documente")
        self.refus("statut_paytech_non_pris_en_charge")

    def test_success_booleen_refuse(self):
        self.donnees["success"] = True
        self.reponse()
        self.refus("consultation_non_acceptee")

    def test_http_401_refuse(self):
        self.reponse(http=401)
        self.refus("consultation_non_acceptee")

    def test_html_refuse(self):
        self.reponse(contenu=b"<!DOCTYPE html><html></html>")
        self.refus("json_verification_invalide")

    def test_json_duplique_refuse(self):
        self.reponse(contenu=b'{"success":1,"success":0}')
        self.refus("json_verification_invalide")

    def test_reseau_pas_de_relance(self):
        self.client.request.side_effect = httpx.ReadTimeout("message sensible")
        self.refus("consultation_reseau_indisponible")
        self.client.request.assert_called_once()

    @override_settings(PAYTECH_ENABLED=False)
    def test_desactivation_sans_reseau(self):
        with self.assertRaises(ImproperlyConfigured):
            self.appeler()
        self.constructeur.assert_not_called()

    def test_atomic_interdit_sans_reseau(self):
        self.connexion.in_atomic_block = True
        with self.assertRaises(ImproperlyConfigured):
            self.appeler()
        self.constructeur.assert_not_called()

    def test_schema_transfer_refuse(self):
        self.donnees = {"success": 1, "transfer": {"state": "success"}}
        self.reponse()
        self.refus("facture_absente")


@override_settings(**CONFIG)
class VerificationLocalePayTechTests(TransactionTestCase):
    def setUp(self):
        utilisateur = get_user_model().objects.create_user(username="verification-paytech-test", password=None)
        self.proprietaire, _ = Proprietaire.objects.get_or_create(
            utilisateur=utilisateur, defaults={"nom": "Verification PayTech"},
        )
        self.proprietaire.email = "verification@example.com"
        self.proprietaire.email_verifie_le = timezone.now()
        self.proprietaire.actif = True
        self.proprietaire.save()
        ParametresAbonnement.objects.get_or_create(pk=1)
        offre = OffreAbonnement.objects.create(
            code="verification-paytech", nom="Mensuelle", type_offre="mensuelle", prix=Decimal("3000"),
        )
        self.paiement, _ = preparer_transaction_abonnement(
            proprietaire_id=self.proprietaire.pk, offre_code=offre.code, prestataire="paytech",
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
            "environnement_local": "test", "devise_locale": "XOF",
        }
        p = patch.object(services, "consulter_facture_paytech", return_value=self.resultat)
        self.consulter = p.start()
        self.addCleanup(p.stop)

    def verifier(self):
        return services.verifier_paiement_abonnement_paytech(
            proprietaire_id=self.proprietaire.pk, transaction_id=self.paiement.pk,
        )

    def test_confirmation_sans_attribution(self):
        periodes = Abonnement.objects.count()
        paiement, nouveau = self.verifier()
        self.assertTrue(nouveau)
        self.assertEqual(paiement.statut, "payee")
        self.assertEqual(paiement.environnement, "test")
        self.assertEqual(paiement.dernier_code_prestataire, "1")
        self.assertIsNotNone(paiement.paiement_confirme_le)
        self.assertIsNone(paiement.abonnement_id)
        self.assertEqual(Abonnement.objects.count(), periodes)

    def test_confirmation_repetee_idempotente(self):
        paiement, _ = self.verifier()
        date = paiement.paiement_confirme_le
        paiement, nouveau = self.verifier()
        self.assertFalse(nouveau)
        self.assertEqual(paiement.paiement_confirme_le, date)
        self.assertEqual(NotificationAbonnement.objects.filter(transaction=paiement, type_notification="paiement_confirme").count(), 1)

    def test_reseau_hors_transaction(self):
        def repondre(**arguments):
            self.assertFalse(connection.in_atomic_block)
            self.assertTrue(connection.get_autocommit())
            return self.resultat
        self.consulter.side_effect = repondre
        self.verifier()

    def test_running_reste_en_attente(self):
        self.resultat.update(etat_paytech="running", statut="pending")
        paiement, nouveau = self.verifier()
        self.assertFalse(nouveau)
        self.assertEqual(paiement.statut, "en_attente")
        self.assertIsNone(paiement.paiement_confirme_le)

    def test_regression_ne_retrograde_pas_paiement(self):
        paiement, _ = self.verifier()
        date = paiement.paiement_confirme_le
        self.resultat.update(etat_paytech="running", statut="pending")
        with self.assertRaises(ErreurPayTech):
            self.verifier()
        paiement.refresh_from_db()
        self.assertEqual(paiement.statut, "payee")
        self.assertEqual(paiement.paiement_confirme_le, date)
        self.assertTrue(paiement.a_verifier)

    def test_erreur_reseau_conserve_confirmation(self):
        paiement, _ = self.verifier()
        self.consulter.side_effect = ErreurPayTech("consultation_reseau_indisponible", creation_incertaine=False)
        with self.assertRaises(ErreurPayTech):
            self.verifier()
        paiement.refresh_from_db()
        self.assertEqual(paiement.statut, "payee")
        self.assertTrue(paiement.a_verifier)

    def test_incoherence_montant_ne_confirme_pas(self):
        self.resultat["montant"] = Decimal("103")
        with self.assertRaises(ErreurPayTech):
            self.verifier()
        self.paiement.refresh_from_db()
        self.assertEqual(self.paiement.statut, "en_attente")
        self.assertIsNone(self.paiement.paiement_confirme_le)
        self.assertTrue(self.paiement.a_verifier)

    def test_reference_modifiee_pendant_reseau_refusee(self):
        def repondre(**arguments):
            TransactionAbonnement.objects.filter(pk=self.paiement.pk).update(reference_prestataire="autre_token_factice")
            return self.resultat
        self.consulter.side_effect = repondre
        with self.assertRaises(ErreurPayTech):
            self.verifier()
        self.paiement.refresh_from_db()
        self.assertEqual(self.paiement.statut, "en_attente")

    def test_tentative_paydunya_refusee(self):
        self.paiement.prestataire = "paydunya"
        self.paiement.save(update_fields=["prestataire"])
        with self.assertRaises(ValidationError):
            self.verifier()
        self.consulter.assert_not_called()

    def test_alerte_manuelle_conservee(self):
        self.paiement.a_verifier = True
        self.paiement.motif_verification = "Examen manuel conserve"
        self.paiement.save()
        paiement, _ = self.verifier()
        self.assertEqual(paiement.statut, "payee")
        self.assertTrue(paiement.a_verifier)
        self.assertEqual(paiement.motif_verification, "Examen manuel conserve")

    def test_alerte_technique_resolue(self):
        self.paiement.a_verifier = True
        self.paiement.creation_resultat_incertain = True
        self.paiement.motif_verification = "Creation PayTech a examiner : erreur_creation_interne"
        self.paiement.save()
        paiement, _ = self.verifier()
        self.assertFalse(paiement.a_verifier)
        self.assertFalse(paiement.creation_resultat_incertain)
        self.assertEqual(paiement.motif_verification, "")

    def test_atomic_appelant_refuse(self):
        with transaction.atomic():
            with self.assertRaises(ImproperlyConfigured):
                self.verifier()
        self.consulter.assert_not_called()
