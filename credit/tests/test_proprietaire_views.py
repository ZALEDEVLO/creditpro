from datetime import timedelta
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from credit.models import Abonnement, Proprietaire
from credit.tests.abonnement_fixtures import (
    preparer_abonnements_mouvements,
)
from credit.views import PREUVE_CONNEXION


@override_settings(USE_TZ=True, TIME_ZONE="Africa/Dakar")
class ProprietaireViewsTests(TestCase):
    def setUp(self):
        self.maintenant = timezone.now()

        self.utilisateur = get_user_model().objects.create_user(
            username="proprietaire_views",
            password=None,
        )

        self.proprietaire = Proprietaire.objects.create(
            utilisateur=self.utilisateur,
            nom="Propriétaire principal",
            email="proprietaire-vues@example.com",
            email_verifie_le=(
                self.maintenant - timedelta(days=1)
            ),
            telephone="771234567",
            nom_activite="Activité initiale",
            actif=True,
        )

        autre_utilisateur = get_user_model().objects.create_user(
            username="autre_proprietaire_views",
            password=None,
        )

        self.autre = Proprietaire.objects.create(
            utilisateur=autre_utilisateur,
            nom="Nom confidentiel étranger",
            email="email-confidentiel@example.com",
            email_verifie_le=(
                self.maintenant - timedelta(days=1)
            ),
            actif=True,
        )

        self.routes = (
            "credit:proprietaire_accueil",
            "credit:proprietaire_profil",
            "credit:proprietaire_entreprise",
        )

        self.cas = (
            (
                "credit:proprietaire_profil",
                {
                    "nom": "Nom modifié",
                    "telephone": "779876543",
                },
            ),
            (
                "credit:proprietaire_entreprise",
                {
                    "nom_activite": "Entreprise modifiée",
                    "adresse": "Dakar",
                    "email_professionnel": "Contact@Entreprise.Example",
                    "secteur_activite": "Commerce",
                    "description_activite": "Vente de fournitures",
                },
            ),
        )

        self._connecter(self.client)

    def _connecter(self, client):
        client.force_login(self.utilisateur)

        session = client.session
        session[PREUVE_CONNEXION] = {
            "utilisateur_id": str(self.utilisateur.pk),
            "email": self.proprietaire.email,
            "email_verifie_le": (
                self.proprietaire.email_verifie_le.isoformat()
            ),
        }
        session.save()

    def _etat_base(self):
        return {
            "proprietaires": list(
                Proprietaire.objects.order_by("pk").values()
            ),
            "utilisateurs": list(
                get_user_model().objects.order_by("pk").values()
            ),
            "abonnements": list(
                Abonnement.objects.order_by("pk").values()
            ),
        }

    def test_accueil_affiche_compte_et_liens(self):
        response = self.client.get(
            reverse("credit:proprietaire_accueil"),
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response,
            "credit/proprietaire/espace.html",
        )
        self.assertContains(response, self.proprietaire.nom)
        self.assertContains(response, self.proprietaire.email)

        for route in self.routes:
            self.assertContains(
                response,
                f'href="{reverse(route)}"',
            )

        self.assertNotContains(response, self.autre.nom)
        self.assertNotContains(response, self.autre.email)

    def test_get_formulaires_ne_modifie_pas_base(self):
        avant = self._etat_base()

        for route, _ in self.cas:
            with self.subTest(route=route):
                response = self.client.get(reverse(route))

                self.assertEqual(response.status_code, 200)
                self.assertFalse(response.context["form"].is_bound)
                self.assertEqual(
                    response.context["form"].instance.pk,
                    self.proprietaire.pk,
                )
                self.assertEqual(self._etat_base(), avant)

    def test_post_profil_enregistre_et_affiche_confirmation(self):
        route, donnees = self.cas[0]

        response = self.client.post(
            reverse(route),
            donnees,
            follow=True,
        )

        self.assertEqual(
            response.redirect_chain,
            [(reverse(route), 302)],
        )
        self.assertContains(
            response,
            "Vos informations personnelles ont été enregistrées.",
        )

        self.proprietaire.refresh_from_db()

        self.assertEqual(self.proprietaire.nom, "Nom modifié")
        self.assertEqual(self.proprietaire.telephone, "779876543")

    def test_post_entreprise_enregistre_et_normalise(self):
        route, donnees = self.cas[1]

        response = self.client.post(
            reverse(route),
            donnees,
            follow=True,
        )

        self.assertEqual(
            response.redirect_chain,
            [(reverse(route), 302)],
        )
        self.assertContains(
            response,
            "Les informations de votre entreprise ont été enregistrées.",
        )

        self.proprietaire.refresh_from_db()

        self.assertEqual(
            self.proprietaire.nom_activite,
            "Entreprise modifiée",
        )
        self.assertEqual(
            self.proprietaire.email_professionnel,
            "contact@entreprise.example",
        )
        self.assertEqual(
            self.proprietaire.email,
            "proprietaire-vues@example.com",
        )

    def test_post_invalide_reaffiche_saisie_sans_mutation(self):
        cas = (
            (
                self.cas[0][0],
                {"nom": "", "telephone": "779876543"},
                "nom",
            ),
            (
                self.cas[1][0],
                {
                    **self.cas[1][1],
                    "email_professionnel": "email-invalide",
                },
                "email_professionnel",
            ),
        )

        avant = self._etat_base()

        for route, donnees, champ in cas:
            with self.subTest(route=route):
                response = self.client.post(
                    reverse(route),
                    donnees,
                )

                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["form"].is_bound)
                self.assertIn(
                    champ,
                    response.context["form"].errors,
                )
                self.assertEqual(
                    response.context["form"][champ].value(),
                    donnees[champ],
                )
                self.assertContains(
                    response,
                    "Veuillez corriger les erreurs",
                )
                self.assertEqual(self._etat_base(), avant)

    def test_pages_et_modifications_accessibles_apres_expiration(self):
        preparer_abonnements_mouvements(self.proprietaire)

        Abonnement.objects.filter(
            proprietaire=self.proprietaire,
        ).update(
            debut_le=self.maintenant - timedelta(days=40),
            echeance_le=self.maintenant - timedelta(days=10),
            fin_grace_le=self.maintenant - timedelta(days=7),
        )

        abonnements_avant = list(
            Abonnement.objects.order_by("pk").values()
        )

        for route in self.routes:
            with self.subTest(route=route, methode="get"):
                self.assertEqual(
                    self.client.get(reverse(route)).status_code,
                    200,
                )

        for route, donnees in self.cas:
            with self.subTest(route=route, methode="post"):
                response = self.client.post(
                    reverse(route),
                    donnees,
                )
                self.assertRedirects(
                    response,
                    reverse(route),
                    fetch_redirect_response=False,
                )

        self.assertEqual(
            list(Abonnement.objects.order_by("pk").values()),
            abonnements_avant,
        )

    def test_anonyme_redirige_vers_connexion_sans_mutation(self):
        self.client.logout()
        avant = self._etat_base()

        for route in self.routes:
            with self.subTest(route=route):
                url = reverse(route)
                response = self.client.get(url)

                self.assertRedirects(
                    response,
                    f"{reverse('credit:connexion')}?next={url}",
                    fetch_redirect_response=False,
                )

        for route, donnees in self.cas:
            response = self.client.post(
                reverse(route),
                donnees,
            )
            self.assertEqual(response.status_code, 302)

        self.assertEqual(self._etat_base(), avant)

    def test_absence_preuve_refuse_get_et_post(self):
        session = self.client.session
        session.pop(PREUVE_CONNEXION, None)
        session.save()

        avant = self._etat_base()

        for route in self.routes:
            self.assertEqual(
                self.client.get(reverse(route)).status_code,
                403,
            )

        for route, donnees in self.cas:
            self.assertEqual(
                self.client.post(reverse(route), donnees).status_code,
                403,
            )

        self.assertEqual(self._etat_base(), avant)

    def test_espace_desactive_refuse_sans_mutation(self):
        Proprietaire.objects.filter(
            pk=self.proprietaire.pk,
        ).update(actif=False)

        avant = self._etat_base()

        for route in self.routes:
            self.assertEqual(
                self.client.get(reverse(route)).status_code,
                403,
            )

        for route, donnees in self.cas:
            self.assertEqual(
                self.client.post(reverse(route), donnees).status_code,
                403,
            )

        self.assertEqual(self._etat_base(), avant)

    def test_identifiant_etranger_et_champs_sensibles_ignores(self):
        autre_avant = list(
            Proprietaire.objects.filter(pk=self.autre.pk).values()
        )

        verification_avant = self.proprietaire.email_verifie_le
        inscription_avant = self.proprietaire.cree_le

        for route, donnees in self.cas:
            response = self.client.post(
                reverse(route),
                {
                    **donnees,
                    "pk": str(self.autre.pk),
                    "proprietaire_id": str(self.autre.pk),
                    "email": "pirate@example.com",
                    "email_verifie_le": "",
                    "actif": "",
                    "is_staff": "1",
                    "is_superuser": "1",
                },
            )
            self.assertEqual(response.status_code, 302)

        self.proprietaire.refresh_from_db()
        self.utilisateur.refresh_from_db()

        self.assertEqual(
            self.proprietaire.email,
            "proprietaire-vues@example.com",
        )
        self.assertEqual(
            self.proprietaire.email_verifie_le,
            verification_avant,
        )
        self.assertEqual(
            self.proprietaire.cree_le,
            inscription_avant,
        )
        self.assertTrue(self.proprietaire.actif)
        self.assertFalse(self.utilisateur.is_staff)
        self.assertFalse(self.utilisateur.is_superuser)

        self.assertEqual(
            list(
                Proprietaire.objects.filter(pk=self.autre.pk).values()
            ),
            autre_avant,
        )

    def test_methodes_non_autorisees_refusees(self):
        avant = self._etat_base()

        for route in self.routes:
            for methode in ("put", "patch", "delete"):
                with self.subTest(route=route, methode=methode):
                    response = getattr(self.client, methode)(
                        reverse(route),
                    )
                    self.assertEqual(response.status_code, 405)

        response = self.client.post(
            reverse("credit:proprietaire_accueil"),
            {},
        )

        self.assertEqual(response.status_code, 405)
        self.assertEqual(self._etat_base(), avant)

    def test_csrf_obligatoire_pour_enregistrement(self):
        client_csrf = Client(
            enforce_csrf_checks=True,
        )
        self._connecter(client_csrf)

        route, donnees = self.cas[0]
        url = reverse(route)
        avant = self._etat_base()

        response = client_csrf.post(url, donnees)

        self.assertEqual(response.status_code, 403)
        self.assertEqual(self._etat_base(), avant)

        response = client_csrf.get(url)

        self.assertEqual(response.status_code, 200)

        nom_cookie_csrf = settings.CSRF_COOKIE_NAME

        self.assertIn(
            nom_cookie_csrf,
            client_csrf.cookies,
            (
                "Le cookie CSRF attendu est absent "
                "après la requête préalable."
            ),
        )

        token = client_csrf.cookies[nom_cookie_csrf].value

        response = client_csrf.post(
            url,
            {
                **donnees,
                "csrfmiddlewaretoken": token,
            },
        )

        self.assertRedirects(
            response,
            url,
            fetch_redirect_response=False,
        )

    def test_lien_mon_espace_actif_sur_tableau_de_bord(self):
        response = self.client.get(
            reverse("credit:tableau_de_bord"),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            f'href="{reverse("credit:proprietaire_accueil")}"',
        )
        self.assertNotContains(
            response,
            "Votre espace personnel sera bientôt disponible",
        )

    def test_erreur_service_reaffiche_formulaire_sans_mutation(self):
        route, donnees = self.cas[0]
        avant = self._etat_base()

        with patch(
            "credit.proprietaire_views.modifier_profil_proprietaire",
            side_effect=ValidationError(
                {"nom": "Erreur de validation du service."}
            ),
        ):
            response = self.client.post(
                reverse(route),
                donnees,
            )

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "Erreur de validation du service.",
        )
        self.assertEqual(
            response.context["form"]["nom"].value(),
            donnees["nom"],
        )
        self.assertEqual(self._etat_base(), avant)
