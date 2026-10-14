import re
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.core.exceptions import PermissionDenied
from django.test import Client, RequestFactory, TestCase
from django.urls import reverse

from credit.administration_views import (
    _controle_acces_administration,
)
from credit.models import (
    ParametresAbonnement,
    RegleExpirationAbonnement,
)


# ==================================================
# TESTS DE LA VUE DES PARAMÈTRES D'ABONNEMENT
# ==================================================
class ParametresAbonnementsViewsTests(TestCase):
    def setUp(self):
        self.url = reverse(
            "administration:parametres_abonnements",
        )

        self.parametres, _ = (
            ParametresAbonnement.objects.update_or_create(
                pk=1,
                defaults={
                    "essai_active": True,
                    "duree_essai_jours": 30,
                    "regle_expiration": (
                        RegleExpirationAbonnement.DELAI_GRACE
                    ),
                    "duree_grace_jours": 3,
                    "seuil_expiration_jours": 7,
                    "renouvellement_anticipe_autorise": True,
                    "modifie_par": None,
                },
            )
        )

        self.administrateur = (
            get_user_model().objects.create_user(
                username="admin_test_parametres_abonnements",
                password=None,
                is_active=True,
                is_staff=True,
                is_superuser=True,
            )
        )

    def _donnees(self, **modifications):
        donnees = {
            "essai_active": "on",
            "duree_essai_jours": "30",
            "regle_expiration": (
                RegleExpirationAbonnement.DELAI_GRACE
            ),
            "duree_grace_jours": "3",
            "seuil_expiration_jours": "7",
        }

        donnees.update(modifications)
        return donnees

    def _etat_configuration(self):
        return (
            ParametresAbonnement.objects
            .values()
            .get(pk=1)
        )

    def _connecter_administrateur(self):
        self.client.force_login(self.administrateur)

    def test_get_affiche_la_page_sans_modifier_la_configuration(self):
        self._connecter_administrateur()
        etat_initial = self._etat_configuration()

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response,
            "credit/administration/parametres/abonnements.html",
        )
        self.assertEqual(
            response.context["page_active"],
            "parametres",
        )
        self.assertEqual(
            response.context["onglet_actif"],
            "abonnements",
        )
        self.assertEqual(
            response.context["parametres"].pk,
            1,
        )

        self.assertContains(
            response,
            'name="csrfmiddlewaretoken"',
        )
        self.assertContains(
            response,
            'value="lecture_seule"',
        )
        self.assertContains(
            response,
            'value="delai_grace"',
        )

        self.assertEqual(
            self._etat_configuration(),
            etat_initial,
        )

    def test_anonyme_redirige_vers_connexion_admin(self):
        etat_initial = self._etat_configuration()

        for methode in ("get", "post"):
            with self.subTest(methode=methode):
                if methode == "get":
                    response = self.client.get(self.url)
                else:
                    response = self.client.post(
                        self.url,
                        self._donnees(
                            duree_essai_jours="14",
                        ),
                    )

                self.assertEqual(response.status_code, 302)

                destination = urlsplit(response.url)

                self.assertEqual(
                    destination.path,
                    reverse("admin:login"),
                )
                self.assertEqual(
                    parse_qs(destination.query).get("next"),
                    [self.url],
                )

        self.assertEqual(
            self._etat_configuration(),
            etat_initial,
        )

    def test_comptes_sans_les_deux_roles_refuses(self):
        etat_initial = self._etat_configuration()

        profils = (
            ("ordinaire", False, False),
            ("staff_seul", True, False),
            ("superuser_seul", False, True),
        )

        for nom, is_staff, is_superuser in profils:
            utilisateur = (
                get_user_model().objects.create_user(
                    username=f"test_parametres_{nom}",
                    password=None,
                    is_active=True,
                    is_staff=is_staff,
                    is_superuser=is_superuser,
                )
            )

            self.client.force_login(utilisateur)

            for methode in ("get", "post"):
                with self.subTest(
                    profil=nom,
                    methode=methode,
                ):
                    if methode == "get":
                        response = self.client.get(self.url)
                    else:
                        response = self.client.post(
                            self.url,
                            self._donnees(
                                duree_essai_jours="14",
                            ),
                        )

                    self.assertEqual(
                        response.status_code,
                        403,
                    )

            self.client.logout()

        self.assertEqual(
            self._etat_configuration(),
            etat_initial,
        )

    def test_controle_acces_refuse_administrateur_inactif(self):
        self.administrateur.is_active = False
        self.administrateur.save(
            update_fields=["is_active"],
        )

        request = RequestFactory().get(self.url)
        request.user = self.administrateur

        with self.assertRaises(PermissionDenied):
            _controle_acces_administration(request)

    def test_post_valide_enregistre_et_identifie_administrateur(self):
        self._connecter_administrateur()
        date_initiale = self.parametres.modifie_le

        response = self.client.post(
            self.url,
            self._donnees(
                duree_essai_jours="14",
                regle_expiration=(
                    RegleExpirationAbonnement.LECTURE_SEULE
                ),
                duree_grace_jours="5",
                seuil_expiration_jours="4",
            ),
        )

        self.assertRedirects(
            response,
            self.url,
            fetch_redirect_response=False,
        )

        self.parametres.refresh_from_db()

        self.assertEqual(
            self.parametres.duree_essai_jours,
            14,
        )
        self.assertEqual(
            self.parametres.regle_expiration,
            RegleExpirationAbonnement.LECTURE_SEULE,
        )
        self.assertEqual(
            self.parametres.duree_grace_jours,
            5,
        )
        self.assertEqual(
            self.parametres.duree_grace_effective_jours,
            0,
        )
        self.assertEqual(
            self.parametres.seuil_expiration_jours,
            4,
        )
        self.assertEqual(
            self.parametres.modifie_par_id,
            self.administrateur.pk,
        )
        self.assertNotEqual(
            self.parametres.modifie_le,
            date_initiale,
        )

        messages = [
            str(message)
            for message in get_messages(
                response.wsgi_request,
            )
        ]

        self.assertIn(
            "Les paramètres des abonnements ont été enregistrés.",
            messages,
        )

    def test_post_identique_ne_modifie_ni_date_ni_auteur(self):
        self._connecter_administrateur()
        etat_initial = self._etat_configuration()

        response = self.client.post(
            self.url,
            self._donnees(),
        )

        self.assertRedirects(
            response,
            self.url,
            fetch_redirect_response=False,
        )
        self.assertEqual(
            self._etat_configuration(),
            etat_initial,
        )

        messages = [
            str(message)
            for message in get_messages(
                response.wsgi_request,
            )
        ]

        self.assertIn(
            "Aucune modification à enregistrer.",
            messages,
        )

    def test_post_invalide_affiche_erreurs_sans_enregistrer(self):
        self._connecter_administrateur()
        etat_initial = self._etat_configuration()

        response = self.client.post(
            self.url,
            self._donnees(
                duree_essai_jours="14",
                seuil_expiration_jours="0",
            ),
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response,
            "credit/administration/parametres/abonnements.html",
        )
        self.assertIn(
            "seuil_expiration_jours",
            response.context["form"].errors,
        )
        self.assertContains(
            response,
            "Les paramètres n'ont pas été enregistrés.",
        )
        self.assertEqual(
            self._etat_configuration(),
            etat_initial,
        )

    def test_configuration_absente_retourne_404_sans_creation(self):
        self._connecter_administrateur()
        self.parametres.delete()

        for methode in ("get", "post"):
            with self.subTest(methode=methode):
                if methode == "get":
                    response = self.client.get(self.url)
                else:
                    response = self.client.post(
                        self.url,
                        self._donnees(),
                    )

                self.assertEqual(
                    response.status_code,
                    404,
                )
                self.assertFalse(
                    ParametresAbonnement.objects.exists(),
                )

    def test_post_ignore_champs_non_autorises(self):
        self._connecter_administrateur()

        autre_utilisateur = (
            get_user_model().objects.create_user(
                username="autre_auteur_parametres",
                password=None,
            )
        )

        response = self.client.post(
            self.url,
            self._donnees(
                duree_essai_jours="14",
                renouvellement_anticipe_autorise="",
                modifie_par=str(autre_utilisateur.pk),
                id="2",
            ),
        )

        self.assertRedirects(
            response,
            self.url,
            fetch_redirect_response=False,
        )

        self.parametres.refresh_from_db()

        self.assertEqual(self.parametres.pk, 1)
        self.assertEqual(
            self.parametres.duree_essai_jours,
            14,
        )
        self.assertTrue(
            self.parametres.renouvellement_anticipe_autorise,
        )
        self.assertEqual(
            self.parametres.modifie_par_id,
            self.administrateur.pk,
        )
        self.assertEqual(
            ParametresAbonnement.objects.count(),
            1,
        )

    def test_post_sans_jeton_csrf_refuse(self):
        client_csrf = Client(enforce_csrf_checks=True)
        client_csrf.force_login(self.administrateur)

        etat_initial = self._etat_configuration()

        response = client_csrf.post(
            self.url,
            self._donnees(
                duree_essai_jours="14",
            ),
        )

        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            self._etat_configuration(),
            etat_initial,
        )

    def test_post_avec_jeton_csrf_valide_accepte(self):
        client_csrf = Client(enforce_csrf_checks=True)
        client_csrf.force_login(self.administrateur)

        page = client_csrf.get(self.url)
        self.assertEqual(page.status_code, 200)

        correspondance = re.search(
            r'name="csrfmiddlewaretoken"\s+value="([^"]+)"',
            page.content.decode(page.charset),
        )

        self.assertIsNotNone(
            correspondance,
            "Le formulaire doit contenir un jeton CSRF.",
        )

        donnees = self._donnees(
            duree_essai_jours="14",
        )
        donnees["csrfmiddlewaretoken"] = (
            correspondance.group(1)
        )

        response = client_csrf.post(
            self.url,
            donnees,
        )

        self.assertRedirects(
            response,
            self.url,
            fetch_redirect_response=False,
        )

        self.parametres.refresh_from_db()

        self.assertEqual(
            self.parametres.duree_essai_jours,
            14,
        )
        self.assertEqual(
            self.parametres.modifie_par_id,
            self.administrateur.pk,
        )

    def test_methodes_non_autorisees_refusees(self):
        self._connecter_administrateur()
        etat_initial = self._etat_configuration()

        for methode in (
            "put",
            "patch",
            "delete",
            "head",
        ):
            with self.subTest(methode=methode):
                response = getattr(
                    self.client,
                    methode,
                )(self.url)

                self.assertEqual(
                    response.status_code,
                    405,
                )

        self.assertEqual(
            self._etat_configuration(),
            etat_initial,
        )