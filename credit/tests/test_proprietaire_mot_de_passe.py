from datetime import timedelta

from django.contrib.auth import (
    HASH_SESSION_KEY,
    SESSION_KEY,
    get_user_model,
)
from django.core.exceptions import PermissionDenied
from django.test import (
    Client,
    RequestFactory,
    TestCase,
    override_settings,
)
from django.urls import reverse
from django.utils import timezone

from credit.models import Abonnement, Proprietaire
from credit.proprietaire_securite_services import (
    changer_mot_de_passe_proprietaire,
)
from credit.tests.abonnement_fixtures import (
    preparer_abonnements_mouvements,
)
from credit.views import PREUVE_CONNEXION


@override_settings(
    USE_TZ=True,
    TIME_ZONE="Africa/Dakar",
    PASSWORD_HASHERS=[
        "django.contrib.auth.hashers.MD5PasswordHasher",
    ],
    AUTH_PASSWORD_VALIDATORS=[
        {
            "NAME": (
                "django.contrib.auth.password_validation."
                "MinimumLengthValidator"
            ),
            "OPTIONS": {"min_length": 12},
        },
        {
            "NAME": (
                "django.contrib.auth.password_validation."
                "CommonPasswordValidator"
            ),
        },
        {
            "NAME": (
                "django.contrib.auth.password_validation."
                "NumericPasswordValidator"
            ),
        },
    ],
)
class ProprietaireMotDePasseTests(TestCase):
    ANCIEN = "Ancien-Kappa!47-Secret"
    NOUVEAU = "Nouveau-Zeta!83-Secret"

    def setUp(self):
        self.maintenant = timezone.now()

        self.utilisateur = get_user_model().objects.create_user(
            username="securite_mot_de_passe",
            password=self.ANCIEN,
        )

        self.proprietaire = Proprietaire.objects.create(
            utilisateur=self.utilisateur,
            nom="Propriétaire sécurité",
            email="securite-mot-de-passe@example.com",
            email_verifie_le=(
                self.maintenant - timedelta(days=1)
            ),
            actif=True,
        )

        self.url_detail = reverse(
            "proprietaire_securite:detail",
        )

        self.url_modifier = reverse(
            "proprietaire_securite:changer_mot_de_passe",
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

    def _donnees(self, **modifications):
        donnees = {
            "old_password": self.ANCIEN,
            "new_password1": self.NOUVEAU,
            "new_password2": self.NOUVEAU,
        }
        donnees.update(modifications)
        return donnees

    def _etat_base(self):
        return {
            "utilisateurs": list(
                get_user_model().objects.order_by("pk").values()
            ),
            "proprietaires": list(
                Proprietaire.objects.order_by("pk").values()
            ),
            "abonnements": list(
                Abonnement.objects.order_by("pk").values()
            ),
        }

    def _requete_service(self):
        request = RequestFactory().post(
            self.url_modifier,
        )
        request.user = self.utilisateur
        request.session = {
            PREUVE_CONNEXION: {
                "utilisateur_id": str(self.utilisateur.pk),
                "email": self.proprietaire.email,
                "email_verifie_le": (
                    self.proprietaire.email_verifie_le.isoformat()
                ),
            },
        }
        return request

    def test_get_affiche_formulaire_sans_mutation(self):
        avant = self._etat_base()

        response = self.client.get(self.url_detail)

        self.assertEqual(response.status_code, 200)

        for champ in (
            "old_password",
            "new_password1",
            "new_password2",
        ):
            self.assertContains(
                response,
                f'name="{champ}"',
            )

        self.assertEqual(self._etat_base(), avant)

    def test_succes_change_mot_de_passe_et_conserve_session(self):
        session_avant = self.client.session
        cle_avant = session_avant.session_key
        preuve_avant = dict(
            session_avant[PREUVE_CONNEXION]
        )

        proprietaires_avant = list(
            Proprietaire.objects.order_by("pk").values()
        )

        response = self.client.post(
            self.url_modifier,
            self._donnees(),
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "Votre mot de passe a été modifié avec succès.",
        )

        self.utilisateur.refresh_from_db()

        self.assertTrue(
            self.utilisateur.check_password(self.NOUVEAU),
        )
        self.assertFalse(
            self.utilisateur.check_password(self.ANCIEN),
        )

        session_apres = self.client.session

        self.assertNotEqual(
            session_apres.session_key,
            cle_avant,
        )
        self.assertEqual(
            session_apres[PREUVE_CONNEXION],
            preuve_avant,
        )
        self.assertEqual(
            session_apres[HASH_SESSION_KEY],
            self.utilisateur.get_session_auth_hash(),
        )
        self.assertEqual(
            session_apres[SESSION_KEY],
            str(self.utilisateur.pk),
        )

        self.assertEqual(
            list(
                Proprietaire.objects.order_by("pk").values()
            ),
            proprietaires_avant,
        )
        self.assertEqual(Abonnement.objects.count(), 0)

    def test_autre_session_est_invalidee(self):
        autre_client = Client()
        self._connecter(autre_client)

        response = self.client.post(
            self.url_modifier,
            self._donnees(),
        )
        self.assertEqual(response.status_code, 302)

        response = autre_client.get(self.url_detail)

        self.assertRedirects(
            response,
            f"{reverse('credit:connexion')}?next={self.url_detail}",
            fetch_redirect_response=False,
        )
        self.assertNotIn(
            SESSION_KEY,
            autre_client.session,
        )

    def test_mot_de_passe_actuel_incorrect_sans_mutation(self):
        avant = self._etat_base()

        response = self.client.post(
            self.url_modifier,
            self._donnees(
                old_password="Incorrect-Kappa!47",
            ),
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "old_password",
            response.context["form_mot_de_passe"].errors,
        )
        self.assertEqual(self._etat_base(), avant)

    def test_confirmation_differente_sans_mutation(self):
        avant = self._etat_base()

        response = self.client.post(
            self.url_modifier,
            self._donnees(
                new_password2="Different-Omega!92",
            ),
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "new_password2",
            response.context["form_mot_de_passe"].errors,
        )
        self.assertEqual(self._etat_base(), avant)

    def test_validateur_refuse_mot_de_passe_trop_court(self):
        avant = self._etat_base()

        response = self.client.post(
            self.url_modifier,
            self._donnees(
                new_password1="Ab!2",
                new_password2="Ab!2",
            ),
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "new_password2",
            response.context["form_mot_de_passe"].errors,
        )
        self.assertEqual(self._etat_base(), avant)

    def test_champs_obligatoires(self):
        avant = self._etat_base()

        response = self.client.post(
            self.url_modifier,
            {},
        )

        self.assertEqual(response.status_code, 200)

        for champ in (
            "old_password",
            "new_password1",
            "new_password2",
        ):
            self.assertIn(
                champ,
                response.context["form_mot_de_passe"].errors,
            )

        self.assertEqual(self._etat_base(), avant)

    def test_absence_preuve_refuse_sans_mutation(self):
        session = self.client.session
        session.pop(PREUVE_CONNEXION, None)
        session.save()

        avant = self._etat_base()

        response = self.client.post(
            self.url_modifier,
            self._donnees(),
        )

        self.assertEqual(response.status_code, 403)
        self.assertEqual(self._etat_base(), avant)

    def test_preuve_forgee_refuse_sans_mutation(self):
        valeurs = {
            "utilisateur_id": "autre-identifiant",
            "email": "autre@example.com",
            "email_verifie_le": "date-invalide",
        }

        for champ, valeur in valeurs.items():
            with self.subTest(champ=champ):
                self._connecter(self.client)

                session = self.client.session
                preuve = dict(session[PREUVE_CONNEXION])
                preuve[champ] = valeur
                session[PREUVE_CONNEXION] = preuve
                session.save()

                avant = self._etat_base()

                response = self.client.post(
                    self.url_modifier,
                    self._donnees(),
                )

                self.assertEqual(response.status_code, 403)
                self.assertEqual(self._etat_base(), avant)

    def test_anonyme_redirige_vers_connexion(self):
        self.client.logout()
        avant = self._etat_base()

        response = self.client.post(
            self.url_modifier,
            self._donnees(),
        )

        self.assertRedirects(
            response,
            f"{reverse('credit:connexion')}?next={self.url_modifier}",
            fetch_redirect_response=False,
        )
        self.assertEqual(self._etat_base(), avant)

    def test_csrf_obligatoire(self):
        client_csrf = Client(enforce_csrf_checks=True)
        self._connecter(client_csrf)

        avant = self._etat_base()

        response = client_csrf.post(
            self.url_modifier,
            self._donnees(),
        )

        self.assertEqual(response.status_code, 403)
        self.assertEqual(self._etat_base(), avant)

    def test_methodes_non_autorisees(self):
        avant = self._etat_base()

        for methode in ("get", "put", "patch", "delete"):
            with self.subTest(methode=methode):
                response = getattr(self.client, methode)(
                    self.url_modifier,
                )
                self.assertEqual(response.status_code, 405)

        response = self.client.post(
            self.url_detail,
            self._donnees(),
        )
        self.assertEqual(response.status_code, 405)
        self.assertEqual(self._etat_base(), avant)

    def test_service_relit_etat_compte_et_espace(self):
        cas = (
            ("utilisateur", {"is_active": False}),
            ("utilisateur", {"is_staff": True}),
            ("utilisateur", {"is_superuser": True}),
            ("proprietaire", {"actif": False}),
        )

        for cible, valeurs in cas:
            with self.subTest(cible=cible, valeurs=valeurs):
                get_user_model().objects.filter(
                    pk=self.utilisateur.pk,
                ).update(
                    is_active=True,
                    is_staff=False,
                    is_superuser=False,
                )
                Proprietaire.objects.filter(
                    pk=self.proprietaire.pk,
                ).update(actif=True)

                request = self._requete_service()

                if cible == "utilisateur":
                    get_user_model().objects.filter(
                        pk=self.utilisateur.pk,
                    ).update(**valeurs)
                else:
                    Proprietaire.objects.filter(
                        pk=self.proprietaire.pk,
                    ).update(**valeurs)

                avant = self._etat_base()

                with self.assertRaises(PermissionDenied):
                    changer_mot_de_passe_proprietaire(
                        request=request,
                        donnees=self._donnees(),
                    )

                self.assertEqual(self._etat_base(), avant)

    def test_identifiants_forges_ne_modifient_pas_autre_compte(self):
        autre_utilisateur = get_user_model().objects.create_user(
            username="autre_securite_mot_de_passe",
            password="Autre-Lambda!64-Secret",
        )

        autre = Proprietaire.objects.create(
            utilisateur=autre_utilisateur,
            nom="Autre propriétaire",
            email="autre-securite@example.com",
            email_verifie_le=self.maintenant,
            actif=True,
        )

        autre_avant = (
            get_user_model().objects
            .filter(pk=autre_utilisateur.pk)
            .values()
            .get()
        )

        response = self.client.post(
            self.url_modifier,
            self._donnees(
                utilisateur_id=str(autre_utilisateur.pk),
                proprietaire_id=str(autre.pk),
                email="pirate@example.com",
                is_staff="1",
                is_superuser="1",
            ),
        )

        self.assertEqual(response.status_code, 302)

        self.utilisateur.refresh_from_db()
        self.proprietaire.refresh_from_db()

        self.assertTrue(
            self.utilisateur.check_password(self.NOUVEAU),
        )
        self.assertFalse(self.utilisateur.is_staff)
        self.assertFalse(self.utilisateur.is_superuser)
        self.assertEqual(
            self.proprietaire.email,
            "securite-mot-de-passe@example.com",
        )
        self.assertEqual(
            (
                get_user_model().objects
                .filter(pk=autre_utilisateur.pk)
                .values()
                .get()
            ),
            autre_avant,
        )

    def test_changement_autorise_apres_expiration(self):
        preparer_abonnements_mouvements(
            self.proprietaire,
        )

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

        response = self.client.post(
            self.url_modifier,
            self._donnees(),
        )

        self.assertEqual(response.status_code, 302)
        self.utilisateur.refresh_from_db()

        self.assertTrue(
            self.utilisateur.check_password(self.NOUVEAU),
        )
        self.assertEqual(
            list(
                Abonnement.objects.order_by("pk").values()
            ),
            abonnements_avant,
        )

    def test_service_refuse_version_ancienne_du_mot_de_passe(self):
        request = self._requete_service()

        utilisateur_actuel = get_user_model().objects.get(
            pk=self.utilisateur.pk,
        )
        utilisateur_actuel.set_password(
            "Modification-Externe!91-Secret",
        )
        utilisateur_actuel.save(update_fields=["password"])

        avant = self._etat_base()

        with self.assertRaises(PermissionDenied):
            changer_mot_de_passe_proprietaire(
                request=request,
                donnees=self._donnees(),
            )

        self.assertEqual(self._etat_base(), avant)

    def test_nouveau_mot_de_passe_identique_refuse(self):
        avant = self._etat_base()

        response = self.client.post(
            self.url_modifier,
            self._donnees(
                new_password1=self.ANCIEN,
                new_password2=self.ANCIEN,
            ),
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "new_password2",
            response.context["form_mot_de_passe"].errors,
        )
        self.assertEqual(self._etat_base(), avant)

    def test_mots_de_passe_non_reaffiches_apres_erreur(self):
        confirmation = "Confirmation-Differente!57"

        response = self.client.post(
            self.url_modifier,
            self._donnees(
                new_password2=confirmation,
            ),
        )

        self.assertEqual(response.status_code, 200)

        for secret in (
            self.ANCIEN,
            self.NOUVEAU,
            confirmation,
            self.utilisateur.password,
        ):
            with self.subTest(secret=secret):
                self.assertNotContains(response, secret)