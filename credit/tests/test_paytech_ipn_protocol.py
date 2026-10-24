"""Validation IPN locale et compatibilite HTTP, sans base ni reseau."""
import hashlib
import hmac
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import UUID

import httpx
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.http import QueryDict
from django.test import SimpleTestCase, override_settings

from credit.paytech_ipn_protocol import analyser_notification_paytech
from credit import paytech_services


CONFIGURATION = {
    "PAYTECH_ENABLED": True,
    "PAYTECH_ENV": "test",
    "PAYTECH_PRODUCTION_CONFIRMED": False,
    "PAYTECH_API_KEY": "cle-factice-ipn",
    "PAYTECH_API_SECRET": "secret-factice-ipn",
    "PAYTECH_PUBLIC_BASE_URL": "https://creditpro.example",
}


@override_settings(**CONFIGURATION)
class ProtocoleIPNPayTechTests(SimpleTestCase):
    def setUp(self):
        self.reference = "11111111-1111-4111-8111-111111111111"
        self.token = "token_factice_ipn_123"
        self.donnees = {
            "type_event": "sale_complete",
            "ref_command": self.reference,
            "item_price": 3000,
            "currency": "XOF",
            "env": "test",
            "token": self.token,
        }
        self.signer()

    def signer(self, *, secret="secret-factice-ipn"):
        texte = f'{self.donnees["item_price"]}|{self.donnees["ref_command"]}|cle-factice-ipn'
        self.donnees["hmac_compute"] = hmac.new(
            secret.encode(), texte.encode(), hashlib.sha256,
        ).hexdigest()

    def analyser(self, **modifications):
        return analyser_notification_paytech(self.donnees | modifications)

    def verifier_refus(self, code, **modifications):
        with self.assertRaises(ValidationError) as erreur:
            self.analyser(**modifications)
        self.assertEqual(erreur.exception.code, code)

    def test_annonce_valide_sans_preuve_financiere(self):
        annonce = self.analyser()
        self.assertEqual(annonce.transaction_id, UUID(self.reference))
        self.assertEqual(annonce.montant, Decimal("3000"))
        self.assertEqual(annonce.environnement, "test")
        self.assertFalse(hasattr(annonce, "paiement_confirme_le"))
        self.assertFalse(hasattr(annonce, "abonnement"))

    def test_token_masque_dans_representation(self):
        self.assertNotIn(self.token, repr(self.analyser()))

    def test_montant_chaine_signe(self):
        self.donnees["item_price"] = "3000"
        self.signer()
        self.assertEqual(self.analyser().montant, Decimal("3000"))

    def test_formulaire_querydict_accepte(self):
        formulaire = QueryDict("", mutable=True)
        for cle, valeur in self.donnees.items():
            formulaire[cle] = str(valeur)
        self.assertEqual(analyser_notification_paytech(formulaire).montant, Decimal("3000"))

    def test_champ_formulaire_duplique_refuse(self):
        formulaire = QueryDict("", mutable=True)
        for cle, valeur in self.donnees.items():
            formulaire[cle] = str(valeur)
        formulaire.appendlist("item_price", "100")
        with self.assertRaises(ValidationError) as erreur:
            analyser_notification_paytech(formulaire)
        self.assertEqual(erreur.exception.code, "champ_ipn_duplique")

    def test_signature_absente_refusee(self):
        self.verifier_refus("hmac_ipn_absent_ou_invalide", hmac_compute=None)

    def test_mauvais_secret_refuse(self):
        self.signer(secret="autre-secret")
        self.verifier_refus("hmac_ipn_non_valide")

    def test_montant_altere_refuse(self):
        self.verifier_refus("hmac_ipn_non_valide", item_price=100)

    def test_reference_alteree_refusee(self):
        self.verifier_refus(
            "hmac_ipn_non_valide",
            ref_command="22222222-2222-4222-8222-222222222222",
        )

    def test_hash_statiques_ne_remplacent_pas_hmac(self):
        self.donnees.pop("hmac_compute")
        self.donnees["api_key_sha256"] = hashlib.sha256(b"cle-factice-ipn").hexdigest()
        self.donnees["api_secret_sha256"] = hashlib.sha256(b"secret-factice-ipn").hexdigest()
        self.verifier_refus("hmac_ipn_absent_ou_invalide")

    def test_type_evenement_non_couvert_par_hmac(self):
        # Illustre pourquoi ce controle ne doit pas confirmer le paiement.
        empreinte = self.donnees["hmac_compute"]
        annonce = self.analyser(type_event="sale_canceled")
        self.assertEqual(annonce.type_event, "sale_canceled")
        self.assertEqual(self.donnees["hmac_compute"], empreinte)

    def test_evenement_transfer_refuse(self):
        self.verifier_refus("evenement_ipn_non_pris_en_charge", type_event="transfer_success")

    def test_evenement_remboursement_refuse(self):
        self.verifier_refus("evenement_ipn_non_pris_en_charge", type_event="refund_complete")

    def test_reference_non_uuid_refusee(self):
        self.verifier_refus("reference_ipn_invalide", ref_command="CMD-autre")

    def test_montants_invalides_refuses(self):
        for valeur in (0, -1, True, 3000.0, "3e3", "3000.5", " 3000"):
            with self.subTest(valeur=valeur):
                self.verifier_refus("montant_ipn_invalide", item_price=valeur)

    def test_devise_incompatible_refusee(self):
        self.verifier_refus("devise_ipn_invalide", currency="EUR")

    def test_devise_minuscules_acceptee(self):
        self.assertEqual(self.analyser(currency="xof").devise, "XOF")

    def test_environnement_incompatible_refuse(self):
        self.verifier_refus("environnement_ipn_incompatible", env="prod")

    def test_token_invalide_refuse(self):
        self.verifier_refus("token_ipn_invalide", token="token/incorrect")

    def test_promotion_active_refusee(self):
        self.verifier_refus("promotion_ipn_non_prise_en_charge", promo_enabled=True)

    def test_montants_detail_differents_refuses(self):
        self.verifier_refus("montants_ipn_incoherents", final_item_price=2900)

    def test_details_sans_promotion_coherents(self):
        annonce = self.analyser(
            promo_enabled=False, initial_item_price=3000, final_item_price=3000,
        )
        self.assertEqual(annonce.montant, Decimal("3000"))

    def test_custom_field_opaque_ignore(self):
        annonce = self.analyser(custom_field="base64-ou-json-non-fiable", client_phone="donnee-privee")
        self.assertFalse(hasattr(annonce, "custom_field"))
        self.assertNotIn("donnee-privee", repr(annonce))

    def test_structure_liste_refusee(self):
        with self.assertRaises(ValidationError) as erreur:
            analyser_notification_paytech([])
        self.assertEqual(erreur.exception.code, "structure_ipn_invalide")

    @override_settings(PAYTECH_ENABLED=False)
    def test_integration_desactivee_refusee(self):
        with self.assertRaises(ImproperlyConfigured):
            self.analyser()

    def test_signature_hexadecimale_majuscules_acceptee(self):
        self.assertEqual(
            self.analyser(hmac_compute=self.donnees["hmac_compute"].upper()).montant,
            Decimal("3000"),
        )


@override_settings(**CONFIGURATION)
class CompatibiliteHTTPPayTechTests(SimpleTestCase):
    def test_creation_http_201_success_un(self):
        token = "token_factice_http201"
        reponse = httpx.Response(201, json={
            "success": 1, "token": token,
            "redirect_url": paytech_services.lien_paiement(token),
        })
        connexion = SimpleNamespace(in_atomic_block=False, get_autocommit=Mock(return_value=True))
        with patch.object(paytech_services, "connection", connexion), patch.object(paytech_services.httpx, "Client") as constructeur:
            client = constructeur.return_value.__enter__.return_value
            client.request.return_value = reponse
            resultat = paytech_services.creer_demande_paiement(
                transaction_id="11111111-1111-4111-8111-111111111111",
                montant=3000, nom_offre="Mensuelle",
                ipn_url="https://creditpro.example/ipn/",
                success_url="https://creditpro.example/retour/",
                cancel_url="https://creditpro.example/annulation/",
            )
            self.assertEqual(resultat["token"], token)
            client.request.assert_called_once()
