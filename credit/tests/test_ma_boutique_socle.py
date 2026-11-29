from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from credit.ma_boutique_services import boutique_visible_pour
from credit.models import Proprietaire
from credit.views import PREUVE_CONNEXION


@override_settings(
    CREDITPRO_MA_BOUTIQUE_PREPARATION_ACTIVE=False,
    CREDITPRO_MA_BOUTIQUE_PROPRIETAIRE_ID=None,
)
class MaBoutiqueSocleTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.proprietaire = Proprietaire.objects.create(
            utilisateur=User.objects.create_user(username="boutique-socle"),
            nom="Proprietaire boutique", email="boutique@example.com",
            email_verifie_le=timezone.now(),
        )
        cls.autre = Proprietaire.objects.create(
            utilisateur=User.objects.create_user(username="autre-socle"),
            nom="Autre proprietaire", email="autre@example.com",
            email_verifie_le=timezone.now(),
        )
        cls.sans_profil = User.objects.create_user(username="sans-profil-socle")

    def activer(self):
        return override_settings(
            CREDITPRO_MA_BOUTIQUE_PREPARATION_ACTIVE=True,
            CREDITPRO_MA_BOUTIQUE_PROPRIETAIRE_ID=self.proprietaire.pk,
        )

    def connecter(self, proprietaire=None, preuve=True):
        proprietaire = proprietaire or self.proprietaire
        proprietaire.refresh_from_db()
        self.client.force_login(proprietaire.utilisateur)
        session = self.client.session
        if preuve:
            session[PREUVE_CONNEXION] = {
                "utilisateur_id": str(proprietaire.utilisateur_id),
                "email": proprietaire.email,
                "email_verifie_le": proprietaire.email_verifie_le.isoformat(),
            }
        session.save()

    def ouvrir(self):
        return self.client.get(reverse("ma_boutique:preparation"))

    def test_desactive_anonyme(self):
        self.assertEqual(self.ouvrir().status_code, 404)

    def test_desactive_proprietaire(self):
        self.connecter()
        self.assertEqual(self.ouvrir().status_code, 404)
        self.assertFalse(boutique_visible_pour(self.proprietaire))

    def test_anonyme_redirige_connexion(self):
        with self.activer():
            self.assertRedirects(self.ouvrir(), reverse("credit:connexion"))

    def test_preuve_session_obligatoire(self):
        self.connecter(preuve=False)
        with self.activer():
            self.assertEqual(self.ouvrir().status_code, 403)

    def test_preuve_alteree_refusee(self):
        self.connecter()
        session = self.client.session
        preuve = session[PREUVE_CONNEXION]
        preuve["email"] = "faux@example.com"
        session[PREUVE_CONNEXION] = preuve
        session.save()
        with self.activer():
            self.assertEqual(self.ouvrir().status_code, 403)

    def test_autre_proprietaire_refuse(self):
        self.connecter(self.autre)
        with self.activer():
            self.assertEqual(self.ouvrir().status_code, 404)

    def test_compte_sans_profil_refuse(self):
        self.client.force_login(self.sans_profil)
        with self.activer():
            self.assertEqual(self.ouvrir().status_code, 403)

    def test_espace_suspendu_refuse(self):
        self.connecter()
        Proprietaire.objects.filter(pk=self.proprietaire.pk).update(actif=False)
        with self.activer():
            self.assertEqual(self.ouvrir().status_code, 403)

    def test_email_change_refuse(self):
        self.connecter()
        Proprietaire.objects.filter(pk=self.proprietaire.pk).update(email="change@example.com")
        with self.activer():
            self.assertEqual(self.ouvrir().status_code, 403)

    def test_compte_staff_refuse(self):
        self.connecter()
        get_user_model().objects.filter(pk=self.proprietaire.utilisateur_id).update(is_staff=True)
        with self.activer():
            self.assertEqual(self.ouvrir().status_code, 403)

    def test_compte_desactive_ne_passe_pas(self):
        self.connecter()
        get_user_model().objects.filter(pk=self.proprietaire.utilisateur_id).update(is_active=False)
        with self.activer():
            self.assertIn(self.ouvrir().status_code, (302, 403))

    def test_configuration_manquante_refusee(self):
        self.connecter()
        with override_settings(CREDITPRO_MA_BOUTIQUE_PREPARATION_ACTIVE=True):
            self.assertEqual(self.ouvrir().status_code, 404)

    def test_configuration_id_invalide_refusee(self):
        self.connecter()
        with self.activer():
            for valeur in (True, 0, -1, "1", "", None):
                with self.subTest(valeur=valeur):
                    with override_settings(CREDITPRO_MA_BOUTIQUE_PROPRIETAIRE_ID=valeur):
                        self.assertEqual(self.ouvrir().status_code, 404)

    def test_activation_chaine_non_acceptee(self):
        self.connecter()
        with self.activer():
            with override_settings(CREDITPRO_MA_BOUTIQUE_PREPARATION_ACTIVE="true"):
                self.assertEqual(self.ouvrir().status_code, 404)

    def test_preparation_ne_simule_pas_connexion_sso(self):
        self.connecter()
        session_avant = dict(self.client.session)
        with self.activer():
            reponse = self.ouvrir()
        self.assertEqual(reponse.status_code, 503)
        self.assertNotIn("Location", reponse)
        self.assertContains(reponse, "pas encore", status_code=503)
        self.assertEqual(self.client.session[PREUVE_CONNEXION], session_avant[PREUVE_CONNEXION])
        self.assertEqual(self.client.session["_auth_user_id"], session_avant["_auth_user_id"])
        self.assertIn("no-store", reponse["Cache-Control"])

    def test_post_refuse(self):
        self.connecter()
        with self.activer():
            reponse = self.client.post(reverse("ma_boutique:preparation"))
        self.assertEqual(reponse.status_code, 405)

    def test_bouton_absent_par_defaut(self):
        self.connecter()
        reponse = self.client.get(reverse("credit:tableau_de_bord"))
        self.assertEqual(reponse.status_code, 200)
        self.assertNotContains(reponse, 'data-ma-boutique="preparation"')

    def test_bouton_visible_proprietaire_associe(self):
        self.connecter()
        with self.activer():
            reponse = self.client.get(reverse("credit:tableau_de_bord"))
        self.assertEqual(reponse.status_code, 200)
        self.assertContains(reponse, 'data-ma-boutique="preparation"')

    def test_bouton_absent_autre_proprietaire(self):
        self.connecter(self.autre)
        with self.activer():
            reponse = self.client.get(reverse("credit:tableau_de_bord"))
        self.assertEqual(reponse.status_code, 200)
        self.assertNotContains(reponse, 'data-ma-boutique="preparation"')


from django.contrib.auth import get_user_model as _get_user_model_sso
from django.test import TestCase as _TestCaseSso, override_settings as _override_settings_sso
from django.urls import reverse as _reverse_sso
from django.utils import timezone as _timezone_sso

from credit.models import Proprietaire as _ProprietaireSso
from credit.views import PREUVE_CONNEXION as _PREUVE_SSO

URL_DEPART_SSO_TEST = "https://nafore.example/liaison/creditpro/connexion/"


class MaBoutiqueSsoTests(_TestCaseSso):
    @classmethod
    def setUpTestData(cls):
        User = _get_user_model_sso()
        cls.proprietaire = _ProprietaireSso.objects.create(
            utilisateur=User.objects.create_user(username="boutique-sso"),
            nom="Proprietaire boutique SSO", email="boutique-sso@example.com",
            email_verifie_le=_timezone_sso.now(),
        )
        cls.autre = _ProprietaireSso.objects.create(
            utilisateur=User.objects.create_user(username="autre-sso"),
            nom="Autre proprietaire SSO", email="autre-sso@example.com",
            email_verifie_le=_timezone_sso.now(),
        )

    def connecter(self, profil=None, preuve=True):
        profil = profil or self.proprietaire
        profil.refresh_from_db()
        self.client.force_login(profil.utilisateur)
        if preuve:
            session = self.client.session
            session[_PREUVE_SSO] = {
                "utilisateur_id": str(profil.utilisateur_id), "email": profil.email,
                "email_verifie_le": profil.email_verifie_le.isoformat(),
            }
            session.save()

    def activer(self, url=URL_DEPART_SSO_TEST, actif=True):
        return _override_settings_sso(
            CREDITPRO_MA_BOUTIQUE_PREPARATION_ACTIVE=actif,
            CREDITPRO_MA_BOUTIQUE_PROPRIETAIRE_ID=self.proprietaire.pk,
            CREDITPRO_MA_BOUTIQUE_SSO_URL=url,
        )

    def ouvrir(self):
        return self.client.get(_reverse_sso("ma_boutique:preparation"))

    def test_sso_01_redirige_vers_depart_nafore(self):
        self.connecter()
        with self.activer():
            reponse = self.ouvrir()
        self.assertEqual(reponse.status_code, 302)
        self.assertEqual(reponse["Location"], URL_DEPART_SSO_TEST)
        self.assertIn("no-store", reponse["Cache-Control"])
        self.assertEqual(reponse["Referrer-Policy"], "no-referrer")

    def test_sso_02_sans_url_la_preparation_reste_503(self):
        self.connecter()
        with self.activer(url=None):
            reponse = self.ouvrir()
        self.assertEqual(reponse.status_code, 503)
        self.assertNotIn("Location", reponse)

    def test_sso_03_urls_invalides_ne_redirigent_pas(self):
        self.connecter()
        invalides = (
            "", 5, True,
            "http://nafore.example/liaison/creditpro/connexion/",
            "https://nafore.example/autre/",
            "https://nafore.example/liaison/creditpro/connexion/?x=1",
            "https://nafore.example/liaison/creditpro/connexion/?",
            "https://nafore.example/liaison/creditpro/connexion/#f",
            "https://user:pw@nafore.example/liaison/creditpro/connexion/",
            "//nafore.example/liaison/creditpro/connexion/",
            "https://nafore.example\\@autre.example/liaison/creditpro/connexion/",
            "https://nafore.example/liaison/creditpro/connexion/ ",
        )
        for valeur in invalides:
            with self.subTest(url=valeur):
                with self.activer(url=valeur):
                    reponse = self.ouvrir()
                self.assertEqual(reponse.status_code, 503)
                self.assertNotIn("Location", reponse)

    def test_sso_04_autre_proprietaire_refuse(self):
        self.connecter(self.autre)
        with self.activer():
            self.assertEqual(self.ouvrir().status_code, 404)

    def test_sso_05_anonyme_va_a_la_connexion_creditpro(self):
        with self.activer():
            reponse = self.ouvrir()
        self.assertEqual(reponse.status_code, 302)
        self.assertEqual(reponse["Location"], _reverse_sso("credit:connexion"))

    def test_sso_06_fonction_desactivee_donne_404(self):
        self.connecter()
        with self.activer(actif=False):
            self.assertEqual(self.ouvrir().status_code, 404)

    def test_sso_07_preuve_session_obligatoire(self):
        self.connecter(preuve=False)
        with self.activer():
            reponse = self.ouvrir()
        self.assertEqual(reponse.status_code, 403)
        self.assertNotIn("Location", reponse)

    def test_sso_08_espace_suspendu_refuse(self):
        self.connecter()
        _ProprietaireSso.objects.filter(pk=self.proprietaire.pk).update(actif=False)
        with self.activer():
            reponse = self.ouvrir()
        self.assertEqual(reponse.status_code, 403)
        self.assertNotIn("Location", reponse)

    def test_sso_09_post_refuse(self):
        self.connecter()
        with self.activer():
            self.assertEqual(self.client.post(_reverse_sso("ma_boutique:preparation")).status_code, 405)
