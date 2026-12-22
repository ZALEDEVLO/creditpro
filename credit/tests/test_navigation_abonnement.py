from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from credit.context_processors import navigation_proprietaire
from credit.models import Abonnement, Proprietaire
from credit.tests.abonnement_fixtures import (
    preparer_abonnements_mouvements,
)
from credit.views import PREUVE_CONNEXION


@override_settings(USE_TZ=True, TIME_ZONE="Africa/Dakar")
class NavigationAbonnementTests(TestCase):
    """Teste le contexte commun et la navigation selon l'abonnement."""

    def setUp(self):
        self.maintenant = timezone.now()
        self.factory = RequestFactory()

        self.utilisateur = get_user_model().objects.create_user(
            username="navigation_abonnement",
            password=None,
        )

        self.proprietaire = Proprietaire.objects.create(
            utilisateur=self.utilisateur,
            nom="Propriétaire navigation",
            email="navigation@example.com",
            email_verifie_le=(
                self.maintenant - timedelta(days=1)
            ),
            actif=True,
        )

        self.routes = (
            "credit:tableau_de_bord",
            "credit:client_liste",
            "credit:fournisseur_liste",
        )

        self.client.force_login(self.utilisateur)

        session = self.client.session
        session[PREUVE_CONNEXION] = self._preuve()
        session.save()

    def _preuve(self):
        return {
            "utilisateur_id": str(self.utilisateur.pk),
            "email": self.proprietaire.email,
            "email_verifie_le": (
                self.proprietaire.email_verifie_le.isoformat()
            ),
        }

    def _requete(self):
        request = self.factory.get("/")
        request.user = self.utilisateur
        request.session = {
            PREUVE_CONNEXION: self._preuve(),
        }
        return request

    def _periode(self, etat="actif"):
        preparer_abonnements_mouvements(self.proprietaire)

        if etat == "actif":
            valeurs = {
                "debut_le": (
                    self.maintenant - timedelta(days=1)
                ),
                "echeance_le": (
                    self.maintenant + timedelta(days=29)
                ),
                "fin_grace_le": (
                    self.maintenant + timedelta(days=32)
                ),
            }

        elif etat == "grace":
            valeurs = {
                "debut_le": (
                    self.maintenant - timedelta(days=31)
                ),
                "echeance_le": (
                    self.maintenant - timedelta(days=1)
                ),
                "fin_grace_le": (
                    self.maintenant + timedelta(days=2)
                ),
            }

        elif etat == "expire":
            valeurs = {
                "debut_le": (
                    self.maintenant - timedelta(days=40)
                ),
                "echeance_le": (
                    self.maintenant - timedelta(days=10)
                ),
                "fin_grace_le": (
                    self.maintenant - timedelta(days=7)
                ),
            }

        elif etat == "futur":
            valeurs = {
                "debut_le": (
                    self.maintenant + timedelta(days=1)
                ),
                "echeance_le": (
                    self.maintenant + timedelta(days=31)
                ),
                "fin_grace_le": (
                    self.maintenant + timedelta(days=34)
                ),
            }

        elif etat == "annule":
            valeurs = {
                "debut_le": (
                    self.maintenant - timedelta(days=1)
                ),
                "echeance_le": (
                    self.maintenant + timedelta(days=29)
                ),
                "fin_grace_le": (
                    self.maintenant + timedelta(days=32)
                ),
                "annule_le": (
                    self.maintenant - timedelta(minutes=1)
                ),
                "motif_annulation": "Annulation de test",
            }

        else:
            raise ValueError(
                f"État de test inconnu : {etat}"
            )

        nombre = Abonnement.objects.filter(
            proprietaire=self.proprietaire,
        ).update(**valeurs)

        self.assertEqual(nombre, 1)

    def _verifier_navigation(self, *, autorise):
        url_creation = reverse(
            "credit:reglement_fournisseur_creer",
        )

        liens_consultation = (
            reverse("credit:client_liste"),
            reverse("credit:fournisseur_liste"),
            reverse("credit:reglement_fournisseur_liste"),
        )

        for route in self.routes:
            with self.subTest(route=route):
                response = self.client.get(reverse(route))

                self.assertEqual(response.status_code, 200)
                self.assertTemplateUsed(
                    response,
                    "credit/base.html",
                )
                self.assertIs(
                    response.context["ecritures_autorisees"],
                    autorise,
                )

                if autorise:
                    self.assertContains(
                        response,
                        f'href="{url_creation}"',
                    )
                else:
                    self.assertNotContains(
                        response,
                        f'href="{url_creation}"',
                    )

                for url in liens_consultation:
                    self.assertContains(
                        response,
                        f'href="{url}"',
                    )

    # --------------------------------------------------
    # Navigation sur les pages hors mouvements
    # --------------------------------------------------
    def test_actif_affiche_lien_sur_pages_communes(self):
        self._periode("actif")
        self._verifier_navigation(autorise=True)

    def test_grace_affiche_lien_sur_pages_communes(self):
        self._periode("grace")
        self._verifier_navigation(autorise=True)

    def test_sans_abonnement_affiche_lien_sur_pages_communes(self):
        self._verifier_navigation(autorise=True)

    def test_expire_affiche_lien_sur_pages_communes(self):
        self._periode("expire")
        self._verifier_navigation(autorise=True)

    def test_futur_affiche_lien_sur_pages_communes(self):
        self._periode("futur")
        self._verifier_navigation(autorise=True)

    def test_annule_affiche_lien_sur_pages_communes(self):
        self._periode("annule")
        self._verifier_navigation(autorise=True)

    # --------------------------------------------------
    # Processeur de contexte
    # --------------------------------------------------
    def test_contexte_actif_ne_modifie_pas_proprietaire(self):
        self._periode("actif")

        contexte = navigation_proprietaire(
            self._requete(),
        )

        self.assertEqual(
            contexte,
            {"ecritures_autorisees": True, "ma_boutique_visible": False, "ma_boutique_sso_pret": False},
        )
        self.assertNotIn("proprietaire", contexte)

    def test_contexte_anonyme_refuse_sans_requete_base(self):
        request = self.factory.get("/")
        request.user = AnonymousUser()

        with self.assertNumQueries(0):
            contexte = navigation_proprietaire(request)

        self.assertEqual(
            contexte,
            {"ecritures_autorisees": False},
        )

    def test_contexte_sans_session_refuse(self):
        self._periode("actif")

        request = self.factory.get("/")
        request.user = self.utilisateur

        with self.assertNumQueries(0):
            contexte = navigation_proprietaire(request)

        self.assertEqual(
            contexte,
            {"ecritures_autorisees": False},
        )

    def test_contexte_sans_preuve_refuse(self):
        self._periode("actif")

        request = self._requete()
        request.session.clear()

        self.assertEqual(
            navigation_proprietaire(request),
            {"ecritures_autorisees": False},
        )

    def test_contexte_preuve_invalide_refuse(self):
        self._periode("actif")

        valeurs_invalides = {
            "utilisateur_id": "identifiant-etranger",
            "email": "autre@example.com",
            "email_verifie_le": "date-invalide",
        }

        for champ, valeur in valeurs_invalides.items():
            with self.subTest(champ=champ):
                request = self._requete()
                request.session[PREUVE_CONNEXION][champ] = valeur

                self.assertEqual(
                    navigation_proprietaire(request),
                    {"ecritures_autorisees": False},
                )

    def test_contexte_compte_inactif_ou_administrateur_refuse(self):
        self._periode("actif")

        cas = (
            {
                "is_active": False,
                "is_staff": False,
                "is_superuser": False,
            },
            {
                "is_active": True,
                "is_staff": True,
                "is_superuser": False,
            },
            {
                "is_active": True,
                "is_staff": False,
                "is_superuser": True,
            },
        )

        for valeurs in cas:
            with self.subTest(**valeurs):
                for champ, valeur in valeurs.items():
                    setattr(
                        self.utilisateur,
                        champ,
                        valeur,
                    )

                self.utilisateur.save(
                    update_fields=list(valeurs),
                )

                with self.assertNumQueries(0):
                    contexte = navigation_proprietaire(
                        self._requete(),
                    )

                self.assertEqual(
                    contexte,
                    {"ecritures_autorisees": False},
                )

    def test_contexte_proprietaire_desactive_refuse(self):
        self._periode("actif")

        Proprietaire.objects.filter(
            pk=self.proprietaire.pk,
        ).update(actif=False)

        self.assertEqual(
            navigation_proprietaire(self._requete()),
            {"ecritures_autorisees": False},
        )

    # --------------------------------------------------
    # Les contrôles des vues restent obligatoires
    # --------------------------------------------------
    def test_pages_communes_refusent_absence_preuve(self):
        self._periode("actif")

        session = self.client.session
        session.pop(PREUVE_CONNEXION, None)
        session.save()

        for route in self.routes:
            with self.subTest(route=route):
                response = self.client.get(reverse(route))

                self.assertEqual(
                    response.status_code,
                    403,
                )