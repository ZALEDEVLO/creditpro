import base64
import hashlib
import json
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase, Client, override_settings
from django.utils import timezone
from jwcrypto import jwk, jwt
from oauth2_provider.models import get_application_model, get_grant_model

from credit.models import Proprietaire
from credit.views import PREUVE_CONNEXION
from .configuration import PREFIXE

CLIENT = "nafore-validation-locale"
SECRET = "secret-fictif-reserve-aux-tests-nafore-1234567890"
CALLBACK = "https://nafore.example/sso/callback/"
ISSUER = "https://creditpro.example/liaison/nafore/oidc"


class FournisseurNaforeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.proprietaire = Proprietaire.objects.create(
            utilisateur=User.objects.create_user(username="oidc-proprietaire"),
            nom="Proprietaire OIDC fictif", email="owner@example.com",
            email_verifie_le=timezone.now(),
        )
        cls.autre = Proprietaire.objects.create(
            utilisateur=User.objects.create_user(username="oidc-autre"),
            nom="Autre proprietaire fictif", email="autre@example.com",
            email_verifie_le=timezone.now(),
        )
        cls.application = get_application_model().objects.create(
            user=cls.proprietaire.utilisateur, client_id=CLIENT, client_secret=SECRET,
            name="NAFORE TEST UNIQUEMENT", client_type="confidential",
            authorization_grant_type="authorization-code", redirect_uris=CALLBACK,
            algorithm="RS256", skip_authorization=False,
        )

    def setUp(self):
        reglage = override_settings(
            CREDITPRO_NAFORE_OIDC_ENABLED=True,
            CREDITPRO_NAFORE_OIDC_PROPRIETAIRE_ID=self.proprietaire.pk,
            CREDITPRO_NAFORE_OIDC_CLIENT_ID=CLIENT,
            CREDITPRO_NAFORE_OIDC_REDIRECT_URI=CALLBACK,
        )
        reglage.enable()
        self.addCleanup(reglage.disable)
        self.verifier = "a" * 64
        self.parametres = {
            "client_id": CLIENT, "redirect_uri": CALLBACK,
            "response_type": "code", "scope": "openid",
            "state": "etat-aleatoire-test-" + "s" * 40,
            "nonce": "nonce-aleatoire-test-" + "n" * 40,
            "code_challenge_method": "S256",
            "code_challenge": base64.urlsafe_b64encode(hashlib.sha256(self.verifier.encode()).digest()).decode().rstrip("="),
        }

    def connecter(self, profil=None, preuve=True):
        profil = profil or self.proprietaire
        self.client.force_login(profil.utilisateur)
        if preuve:
            session = self.client.session
            session[PREUVE_CONNEXION] = {
                "utilisateur_id": str(profil.utilisateur_id), "email": profil.email,
                "email_verifie_le": profil.email_verifie_le.isoformat(),
            }
            session.save()

    def get(self, suffixe, donnees=None, **kwargs):
        return self.client.get(PREFIXE + suffixe, donnees or {}, secure=True, HTTP_HOST="creditpro.example", **kwargs)

    def post(self, suffixe, donnees, **kwargs):
        return self.client.post(PREFIXE + suffixe, donnees, secure=True, HTTP_HOST="creditpro.example", **kwargs)

    def code(self):
        self.connecter()
        formulaire = self.get("authorize/", self.parametres)
        self.assertEqual(formulaire.status_code, 200, formulaire.content[:1000])
        donnees = dict(self.parametres)
        donnees["allow"] = "true"
        reponse = self.post("authorize/", donnees)
        self.assertEqual(reponse.status_code, 302, reponse.content[:1000])
        destination = urlsplit(reponse["Location"])
        self.assertEqual(destination.scheme + "://" + destination.netloc + destination.path, CALLBACK)
        query = parse_qs(destination.query)
        self.assertEqual(query.get("state"), [self.parametres["state"]])
        self.assertIn("code", query, query)
        return query["code"][0]

    def echanger(self, code, verifier=None, secret=SECRET):
        basic = base64.b64encode((CLIENT + ":" + secret).encode()).decode()
        return self.post("token/", {
            "grant_type": "authorization_code", "code": code,
            "redirect_uri": CALLBACK, "code_verifier": self.verifier if verifier is None else verifier,
        }, HTTP_AUTHORIZATION="Basic " + basic)

    def jetons(self):
        reponse = self.echanger(self.code())
        self.assertEqual(reponse.status_code, 200, reponse.content[:1000])
        return reponse.json()

    def test_01_configuration_desactivee(self):
        with override_settings(CREDITPRO_NAFORE_OIDC_ENABLED=False):
            self.assertEqual(self.get(".well-known/openid-configuration").status_code, 404)

    def test_02_association_absente(self):
        with override_settings(CREDITPRO_NAFORE_OIDC_PROPRIETAIRE_ID=None):
            self.assertEqual(self.get(".well-known/openid-configuration").status_code, 404)

    def test_03_https_obligatoire(self):
        reponse = self.client.get(PREFIXE + ".well-known/openid-configuration", HTTP_HOST="creditpro.example")
        self.assertEqual(reponse.status_code, 400)

    def test_04_decouverte(self):
        reponse = self.get(".well-known/openid-configuration")
        self.assertEqual(reponse.status_code, 200, reponse.content[:1000])
        contenu = reponse.json()
        self.assertEqual(contenu["issuer"], ISSUER)
        self.assertEqual(contenu["response_types_supported"], ["code"])
        self.assertEqual(contenu["code_challenge_methods_supported"], ["S256"])
        self.assertEqual(contenu["token_endpoint_auth_methods_supported"], ["client_secret_basic"])
        self.assertNotIn("registration_endpoint", contenu)

    def test_05_jwks_publiques_uniquement(self):
        reponse = self.get(".well-known/jwks.json")
        self.assertEqual(reponse.status_code, 200)
        cles = reponse.json()["keys"]
        self.assertTrue(cles)
        for cle in cles:
            self.assertEqual(cle["kty"], "RSA")
            self.assertFalse(set(cle) & {"d", "p", "q", "dp", "dq", "qi"})

    def test_06_anonyme_connexion(self):
        reponse = self.get("authorize/", self.parametres)
        self.assertEqual(reponse.status_code, 302)
        self.assertEqual(reponse["Location"], "/connexion/")

    def test_07_preuve_email_obligatoire(self):
        self.connecter(preuve=False)
        self.assertEqual(self.get("authorize/", self.parametres).status_code, 403)

    def test_08_autre_proprietaire_refuse(self):
        self.connecter(self.autre)
        self.assertEqual(self.get("authorize/", self.parametres).status_code, 404)

    def test_09_callback_altere_refuse(self):
        self.connecter()
        self.parametres["redirect_uri"] = "https://autre.example/callback/"
        self.assertEqual(self.get("authorize/", self.parametres).status_code, 400)

    def test_10_pkce_absent_refuse(self):
        self.connecter()
        self.parametres.pop("code_challenge")
        self.assertEqual(self.get("authorize/", self.parametres).status_code, 400)

    def test_11_pkce_plain_refuse(self):
        self.connecter()
        self.parametres["code_challenge_method"] = "plain"
        self.assertEqual(self.get("authorize/", self.parametres).status_code, 400)

    def test_12_nonce_absent_refuse(self):
        self.connecter()
        self.parametres.pop("nonce")
        self.assertEqual(self.get("authorize/", self.parametres).status_code, 400)

    def test_13_state_absent_refuse(self):
        self.connecter()
        self.parametres.pop("state")
        self.assertEqual(self.get("authorize/", self.parametres).status_code, 400)

    def test_14_scope_metier_refuse(self):
        self.connecter()
        self.parametres["scope"] = "openid email profile"
        self.assertEqual(self.get("authorize/", self.parametres).status_code, 400)

    def test_15_implicit_refuse(self):
        self.connecter()
        self.parametres["response_type"] = "id_token"
        self.assertEqual(self.get("authorize/", self.parametres).status_code, 400)

    def test_16_code_puis_id_token_signe(self):
        jetons = self.jetons()
        self.assertIn("id_token", jetons)
        cle = jwk.JWK.from_pem(settings.NAFORE_VALIDATION_PUBLIC_KEY.encode())
        verifie = jwt.JWT(jwt=jetons["id_token"], key=cle, algs=["RS256"], check_claims={
            "iss": ISSUER, "aud": CLIENT, "sub": str(self.proprietaire.utilisateur_id),
            "nonce": self.parametres["nonce"], "exp": None, "iat": None,
        })
        claims = json.loads(verifie.claims)
        self.assertGreater(claims["exp"], timezone.now().timestamp())
        self.assertNotIn("email", claims)
        self.assertNotIn("refresh_token", jetons)

    def test_17_code_non_reutilisable(self):
        code = self.code()
        self.assertEqual(self.echanger(code).status_code, 200)
        self.assertEqual(self.echanger(code).status_code, 400)

    def test_18_mauvais_verifier_refuse(self):
        self.assertEqual(self.echanger(self.code(), verifier="z" * 64).status_code, 400)

    def test_19_mauvais_secret_refuse(self):
        self.assertIn(self.echanger(self.code(), secret="incorrect").status_code, (400, 401))

    def test_20_code_expire_refuse(self):
        code = self.code()
        get_grant_model().objects.filter(code=code).update(expires=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.echanger(code).status_code, 400)

    def test_21_suspension_avant_echange_refuse(self):
        code = self.code()
        Proprietaire.objects.filter(pk=self.proprietaire.pk).update(actif=False)
        self.assertEqual(self.echanger(code).status_code, 400)

    def test_22_rafraichissement_refuse(self):
        self.assertEqual(self.post("token/", {"grant_type": "refresh_token"}).status_code, 400)

    def test_23_client_credentials_refuse(self):
        self.assertEqual(self.post("token/", {"grant_type": "client_credentials"}).status_code, 400)

    def test_24_userinfo_sans_jeton(self):
        self.assertEqual(self.get("userinfo/").status_code, 401)

    def test_25_userinfo_jeton_valide(self):
        jetons = self.jetons()
        reponse = self.get("userinfo/", HTTP_AUTHORIZATION="Bearer " + jetons["access_token"])
        self.assertEqual(reponse.status_code, 200, reponse.content[:1000])
        self.assertEqual(reponse.json()["sub"], str(self.proprietaire.utilisateur_id))
        self.assertNotIn("email", reponse.json())

    def test_26_userinfo_apres_suspension_refuse(self):
        jetons = self.jetons()
        Proprietaire.objects.filter(pk=self.proprietaire.pk).update(actif=False)
        reponse = self.get("userinfo/", HTTP_AUTHORIZATION="Bearer " + jetons["access_token"])
        self.assertEqual(reponse.status_code, 401)

    def test_27_jeton_dans_url_refuse(self):
        self.assertEqual(self.get("userinfo/", {"access_token": "jeton"}).status_code, 401)

    def test_28_gestion_applications_non_exposee(self):
        self.connecter()
        self.assertEqual(self.get("applications/").status_code, 404)

    def test_29_consentement_post_exige_csrf(self):
        self.connecter()
        navigateur = Client(enforce_csrf_checks=True)
        navigateur.cookies = self.client.cookies.copy()
        donnees = dict(self.parametres, allow="true")
        reponse = navigateur.post(PREFIXE + "authorize/", donnees, secure=True, HTTP_HOST="creditpro.example")
        self.assertEqual(reponse.status_code, 403)

    def test_30_email_change_session_refusee(self):
        self.connecter()
        Proprietaire.objects.filter(pk=self.proprietaire.pk).update(email="change@example.com")
        self.assertEqual(self.get("authorize/", self.parametres).status_code, 403)


    def soumettre_formulaire(self, retirer=(), **modifications):
        self.connecter()
        donnees = dict(self.parametres, allow="Authorize", claims="null", resource="")
        donnees.update(modifications)
        for nom in retirer:
            donnees.pop(nom, None)
        return self.post("authorize/", donnees)

    def test_31_formulaire_navigateur_accepte_puis_echange(self):
        reponse = self.soumettre_formulaire()
        self.assertEqual(reponse.status_code, 302, reponse.content[:1000])
        destination = urlsplit(reponse["Location"])
        self.assertEqual(destination.scheme + "://" + destination.netloc + destination.path, CALLBACK)
        query = parse_qs(destination.query)
        self.assertEqual(query.get("state"), [self.parametres["state"]])
        self.assertIn("code", query, query)
        echange = self.echanger(query["code"][0])
        self.assertEqual(echange.status_code, 200, echange.content[:1000])
        self.assertIn("id_token", echange.json())

    def test_32_claims_vide_accepte(self):
        reponse = self.soumettre_formulaire(claims="")
        self.assertEqual(reponse.status_code, 302, reponse.content[:1000])

    def test_33_claims_autre_valeur_refuse_sans_code(self):
        for valeur in ("{}", "[]", "0", "NULL", "null ", " null", '["email"]', '{"id_token":{"email":null}}'):
            with self.subTest(claims=valeur):
                reponse = self.soumettre_formulaire(claims=valeur)
                self.assertEqual(reponse.status_code, 400, reponse.content[:1000])
        self.assertEqual(get_grant_model().objects.count(), 0)

    def test_34_resource_non_vide_refuse_sans_code(self):
        for valeur in ("x", "https://nafore.example/"):
            with self.subTest(resource=valeur):
                reponse = self.soumettre_formulaire(resource=valeur)
                self.assertEqual(reponse.status_code, 400, reponse.content[:1000])
        self.assertEqual(get_grant_model().objects.count(), 0)

    def test_35_claims_repete_refuse(self):
        reponse = self.soumettre_formulaire(claims=["null", "null"])
        self.assertEqual(reponse.status_code, 400, reponse.content[:1000])
        self.assertEqual(get_grant_model().objects.count(), 0)

    def test_36_resource_repete_refuse(self):
        reponse = self.soumettre_formulaire(resource=["", ""])
        self.assertEqual(reponse.status_code, 400, reponse.content[:1000])
        self.assertEqual(get_grant_model().objects.count(), 0)

    def test_37_champ_inconnu_refuse(self):
        reponse = self.soumettre_formulaire(prompt="none")
        self.assertEqual(reponse.status_code, 400, reponse.content[:1000])
        self.assertEqual(get_grant_model().objects.count(), 0)
