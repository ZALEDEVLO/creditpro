"""Client PayTech : transport simule, sans base ni paiement reel."""
import json
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.test import SimpleTestCase, override_settings

from credit import paytech_services as services


@override_settings(
    PAYTECH_ENABLED=True,
    PAYTECH_ENV="test",
    PAYTECH_PRODUCTION_CONFIRMED=False,
    PAYTECH_API_KEY="cle-api-factice-tests",
    PAYTECH_API_SECRET="secret-factice-tests",
    PAYTECH_PUBLIC_BASE_URL="https://creditpro.example",
)
class ClientPayTechTests(SimpleTestCase):
    def setUp(self):
        self.parametres = {
            "transaction_id": "11111111-1111-4111-8111-111111111111",
            "montant": 3000,
            "nom_offre": "Mensuelle",
            "ipn_url": "https://creditpro.example/paiements/paytech/ipn/",
            "success_url": "https://creditpro.example/paiements/paytech/retour/",
            "cancel_url": "https://creditpro.example/paiements/paytech/annulation/",
        }
        self.token = "token_factice_123456"
        self.succes = {
            "success": 1, "token": self.token,
            "redirect_url": services.lien_paiement(self.token),
        }
        self.connexion = SimpleNamespace(
            in_atomic_block=False, get_autocommit=Mock(return_value=True),
        )
        p = patch.object(services, "connection", self.connexion)
        p.start()
        self.addCleanup(p.stop)
        p = patch.object(services.httpx, "Client")
        self.client_type = p.start()
        self.addCleanup(p.stop)
        self.client = self.client_type.return_value.__enter__.return_value
        self.reponse(self.succes)

    def reponse(self, donnees=None, *, status=200, content=None):
        if content is not None:
            self.client.request.return_value = httpx.Response(status, content=content)
        else:
            self.client.request.return_value = httpx.Response(status, json=donnees)

    def appeler(self, **modifications):
        return services.creer_demande_paiement(**(self.parametres | modifications))

    def erreur(self, code):
        with self.assertRaises(services.ErreurPayTech) as contexte:
            self.appeler()
        self.assertEqual(contexte.exception.code, code)
        self.assertTrue(contexte.exception.creation_incertaine)
        return contexte.exception

    def test_creation_requete_et_reponse(self):
        resultat = self.appeler()
        self.assertEqual(resultat, {
            "token": self.token, "url_paiement": self.succes["redirect_url"], "success": 1,
        })
        args, kwargs = self.client.request.call_args
        self.assertEqual(args, ("POST", "https://paytech.sn/api/payment/request-payment"))
        self.assertEqual(kwargs["json"]["ref_command"], self.parametres["transaction_id"])
        self.assertEqual(kwargs["json"]["item_price"], 3000)
        self.assertEqual(kwargs["json"]["env"], "test")
        self.assertEqual(json.loads(kwargs["json"]["custom_field"]), {
            "transaction_abonnement_id": self.parametres["transaction_id"],
        })
        self.assertEqual(kwargs["headers"]["API_KEY"], "cle-api-factice-tests")
        self.assertEqual(kwargs["headers"]["API_SECRET"], "secret-factice-tests")
        self.client.request.assert_called_once()

    def test_options_transport_securisees(self):
        self.appeler()
        options = self.client_type.call_args.kwargs
        self.assertTrue(options["verify"])
        self.assertFalse(options["follow_redirects"])
        self.assertFalse(options["trust_env"])

    @override_settings(PAYTECH_ENABLED=False)
    def test_integration_desactivee_sans_reseau(self):
        with self.assertRaises(ImproperlyConfigured):
            self.appeler()
        self.client_type.assert_not_called()

    @override_settings(PAYTECH_API_SECRET="")
    def test_identifiant_absent_sans_reseau(self):
        with self.assertRaises(ImproperlyConfigured):
            self.appeler()
        self.client_type.assert_not_called()

    @override_settings(PAYTECH_ENV="prod")
    def test_production_non_confirmee_sans_reseau(self):
        with self.assertRaises(ImproperlyConfigured):
            self.appeler()
        self.client_type.assert_not_called()

    @override_settings(PAYTECH_ENV="prod", PAYTECH_PRODUCTION_CONFIRMED=True)
    def test_configuration_production_explicitement_confirmee(self):
        self.appeler()
        self.assertEqual(self.client.request.call_args.kwargs["json"]["env"], "prod")

    @override_settings(PAYTECH_ENV="incorrect")
    def test_environnement_invalide_sans_reseau(self):
        with self.assertRaises(ImproperlyConfigured):
            self.appeler()
        self.client_type.assert_not_called()

    def test_transaction_atomique_interdite_sans_reseau(self):
        self.connexion.in_atomic_block = True
        with self.assertRaises(ImproperlyConfigured):
            self.appeler()
        self.client_type.assert_not_called()

    def test_autocommit_desactive_interdit_sans_reseau(self):
        self.connexion.get_autocommit.return_value = False
        with self.assertRaises(ImproperlyConfigured):
            self.appeler()
        self.client_type.assert_not_called()

    def test_reference_invalide_sans_reseau(self):
        with self.assertRaises(ValidationError):
            self.appeler(transaction_id="invalide")
        self.client_type.assert_not_called()

    def test_montants_invalides_sans_reseau(self):
        for valeur in [0, -1, True, "1.5", "NaN", "Infinity"]:
            with self.subTest(valeur=valeur), self.assertRaises(ValidationError):
                self.appeler(montant=valeur)
        self.client_type.assert_not_called()

    def test_devise_invalide_sans_reseau(self):
        with self.assertRaises(ValidationError):
            self.appeler(devise="EUR")
        self.client_type.assert_not_called()

    def test_origine_externe_interdite_sans_reseau(self):
        with self.assertRaises(ImproperlyConfigured):
            self.appeler(ipn_url="https://autre.example/ipn/")
        self.client_type.assert_not_called()

    def test_http_non_chiffre_interdit_sans_reseau(self):
        with self.assertRaises(ImproperlyConfigured):
            self.appeler(success_url="http://creditpro.example/retour/")
        self.client_type.assert_not_called()

    def test_canal_wave(self):
        self.appeler(moyen_paiement="wave")
        self.assertEqual(self.client.request.call_args.kwargs["json"]["target_payment"], "Wave")

    def test_canal_orange_money(self):
        self.appeler(moyen_paiement="orange_money")
        self.assertEqual(self.client.request.call_args.kwargs["json"]["target_payment"], "Orange Money")

    def test_canal_invalide_sans_reseau(self):
        with self.assertRaises(ValidationError):
            self.appeler(moyen_paiement="inconnu")
        self.client_type.assert_not_called()

    def test_erreur_reseau_sans_relance(self):
        self.client.request.side_effect = httpx.ConnectError("message technique sensible")
        erreur = self.erreur("reseau_indisponible")
        self.assertNotIn("sensible", str(erreur))
        self.client.request.assert_called_once()

    def test_reponse_http_refusee(self):
        self.reponse({"success": -1, "message": "texte non expose"}, status=403)
        erreur = self.erreur("reponse_non_acceptee")
        self.assertEqual(erreur.http_prestataire, 403)
        self.assertEqual(erreur.succes_prestataire, -1)
        self.assertNotIn("texte non expose", str(erreur))

    def test_refus_metier_http_200(self):
        self.reponse({"success": -1})
        self.erreur("reponse_non_acceptee")

    def test_booleen_pas_accepte_comme_succes_numerique(self):
        self.reponse(self.succes | {"success": True})
        self.erreur("reponse_non_acceptee")

    def test_chaine_pas_acceptee_comme_succes_numerique(self):
        self.reponse(self.succes | {"success": "1"})
        self.erreur("reponse_non_acceptee")

    def test_json_invalide(self):
        self.reponse(content=b"pas du JSON")
        self.erreur("json_invalide")

    def test_cles_json_dupliquees_refusees(self):
        self.reponse(content=b'{"success":1,"success":0}')
        self.erreur("json_invalide")

    def test_structure_liste_refusee(self):
        self.reponse([])
        self.erreur("structure_invalide")

    def test_reponse_trop_volumineuse(self):
        self.reponse(content=b"x" * (services.MAX_REPONSE + 1))
        self.erreur("reponse_trop_volumineuse")

    def test_token_invalide(self):
        self.reponse(self.succes | {"token": "token/avec/slash"})
        self.erreur("token_creation_inattendu")

    def test_url_paiement_externe_refusee_token_conserve_pour_rapprochement(self):
        self.reponse(self.succes | {"redirect_url": "https://autre.example/checkout"})
        erreur = self.erreur("lien_creation_inattendu")
        self.assertEqual(erreur.token_recupere, self.token)
        self.assertNotIn(self.token, str(erreur))

    def test_alias_redirect_url_documente(self):
        self.reponse({"success": 1, "token": self.token, "redirectUrl": self.succes["redirect_url"]})
        self.assertEqual(self.appeler()["url_paiement"], self.succes["redirect_url"])

    def test_alias_contradictoires_refuses(self):
        self.reponse(self.succes | {"redirectUrl": "https://autre.example/checkout"})
        self.erreur("lien_creation_inattendu")
