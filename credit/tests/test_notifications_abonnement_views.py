"""Tests des notifications d'abonnement du propriétaire.

Couvre :
- l'authentification et la preuve de connexion ;
- l'isolation entre propriétaires ;
- la protection CSRF ;
- le marquage comme lu ;
- la pagination ;
- le rendu ciblé du template et de la navigation.

Le véritable template de notifications et la véritable navigation
sont utilisés. Seul credit/base.html est remplacé par une structure
minimale pour isoler cette rubrique.

Les tests utilisent exclusivement la base de test Django.
"""

from copy import deepcopy
from decimal import Decimal
from html.parser import HTMLParser
from unittest.mock import patch
from uuid import uuid4

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from credit.models import (
    NotificationAbonnement,
    OffreAbonnement,
    Proprietaire,
    TransactionAbonnement,
    TypeNotificationAbonnement,
)
from credit.views import PREUVE_CONNEXION


# ==================================================
# CONFIGURATION DES TEMPLATES POUR LES TESTS
# ==================================================
TEMPLATES_TEST = deepcopy(settings.TEMPLATES)

for moteur in TEMPLATES_TEST:
    if (
        moteur["BACKEND"]
        != "django.template.backends.django.DjangoTemplates"
    ):
        continue

    options = moteur.setdefault("OPTIONS", {})
    chargeurs = options.get("loaders")

    if chargeurs is None:
        chargeurs = [
            "django.template.loaders.filesystem.Loader",
        ]

        if moteur.get("APP_DIRS", False):
            chargeurs.append(
                "django.template.loaders.app_directories.Loader"
            )

    moteur["APP_DIRS"] = False

    options["loaders"] = [
        (
            "django.template.loaders.locmem.Loader",
            {
                "credit/base.html": (
                    "<!doctype html>"
                    "<html>"
                    "<head>"
                    "{% block title %}{% endblock %}"
                    "{% block extra_css %}{% endblock %}"
                    "</head>"
                    "<body>"
                    "{% block content %}{% endblock %}"
                    "</body>"
                    "</html>"
                ),
            },
        ),
        *chargeurs,
    ]

    processeurs = list(
        options.get("context_processors", [])
    )

    processeur_requete = (
        "django.template.context_processors.request"
    )

    if processeur_requete not in processeurs:
        processeurs.append(processeur_requete)

    options["context_processors"] = processeurs


# ==================================================
# ANALYSE DES ONGLETS ACTIFS
# ==================================================
class OngletsParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.dans_navigation = False
        self.actifs = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)

        classes = attrs.get("class", "").split()

        if (
            tag == "nav"
            and "proprietaire-tabs" in classes
        ):
            self.dans_navigation = True

        if tag == "a" and self.dans_navigation:
            if (
                attrs.get("aria-current") == "page"
                or "is-current" in classes
            ):
                self.actifs.append(
                    attrs.get("href")
                )

    def handle_endtag(self, tag):
        if tag == "nav":
            self.dans_navigation = False


# ==================================================
# TESTS DES VUES DE NOTIFICATIONS
# ==================================================
@override_settings(
    TEMPLATES=TEMPLATES_TEST,
    PAYDUNYA_ENABLED=False,
    PAYDUNYA_TEST_ATTRIBUTION_ENABLED=False,
    STATIC_URL="/static/",
    STORAGES={
        "default": {
            "BACKEND": (
                "django.core.files.storage.FileSystemStorage"
            ),
        },
        "staticfiles": {
            "BACKEND": (
                "django.contrib.staticfiles.storage."
                "StaticFilesStorage"
            ),
        },
    },
)
class NotificationsAbonnementViewsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()

        cls.user = User.objects.create_user(
            username="notif_local_1",
            password=None,
            is_active=True,
            is_staff=False,
            is_superuser=False,
        )

        cls.autre_user = User.objects.create_user(
            username="notif_local_2",
            password=None,
            is_active=True,
            is_staff=False,
            is_superuser=False,
        )

        cls.proprietaire = Proprietaire.objects.create(
            utilisateur=cls.user,
            nom="Propriétaire notifications 1",
            email="notifications1@example.com",
            email_verifie_le=timezone.now(),
            actif=True,
        )

        cls.autre_proprietaire = Proprietaire.objects.create(
            utilisateur=cls.autre_user,
            nom="Propriétaire notifications 2",
            email="notifications2@example.com",
            email_verifie_le=timezone.now(),
            actif=True,
        )

        cls.offre = OffreAbonnement.objects.create(
            code="offre-notifications",
            nom="Offre de test notifications",
            type_offre="mensuelle",
            prix=Decimal("1000"),
            active=True,
        )

        cls.paiement = cls._transaction(
            cls.proprietaire,
            "OFFRE_VISIBLE_COMPTE_1",
        )

        cls.autre_paiement = cls._transaction(
            cls.autre_proprietaire,
            "OFFRE_PRIVEE_COMPTE_2",
        )

        cls.notification = (
            NotificationAbonnement.objects.create(
                transaction=cls.paiement,
                type_notification=(
                    TypeNotificationAbonnement
                    .VERIFICATION_REQUISE
                ),
            )
        )

        cls.autre_notification = (
            NotificationAbonnement.objects.create(
                transaction=cls.autre_paiement,
                type_notification=(
                    TypeNotificationAbonnement
                    .VERIFICATION_REQUISE
                ),
            )
        )

    @classmethod
    def _transaction(cls, proprietaire, nom):
        return TransactionAbonnement.objects.create(
            proprietaire=proprietaire,
            offre=cls.offre,
            nom_offre_applique=nom,
            type_offre_applique="mensuelle",
            montant=Decimal("1000"),
            devise="XOF",
            environnement="test",
            statut="preparee",
            email_facturation=proprietaire.email,
        )

    def _connecter(self, client):
        """Prépare une session propriétaire complète."""

        client.force_login(self.user)

        session = client.session

        session[PREUVE_CONNEXION] = {
            "utilisateur_id": str(self.user.pk),
            "email": self.proprietaire.email,
            "email_verifie_le": (
                self.proprietaire
                .email_verifie_le
                .isoformat()
            ),
        }

        session.save()

    def setUp(self):
        self._connecter(self.client)

        self.url = reverse(
            "proprietaire_abonnement:notifications"
        )

        reseau = patch(
            "httpx.Client",
            side_effect=AssertionError(
                "Réseau interdit dans ces tests"
            ),
        )

        self.reseau = reseau.start()

        self.addCleanup(reseau.stop)
        self.addCleanup(
            self.reseau.assert_not_called
        )

    def _url_lire(self, notification=None):
        if notification is None:
            notification = self.notification

        return reverse(
            "proprietaire_abonnement:notification_lire",
            kwargs={
                "pk": notification.pk,
            },
        )

    # ==================================================
    # AUTHENTIFICATION
    # ==================================================
    def test_liste_non_connecte_redirige(self):
        self.client.logout()

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            302,
        )

        self.assertTrue(
            response.url.startswith(
                reverse("credit:connexion") + "?next="
            )
        )

    def test_lecture_non_connecte_ne_modifie_pas(self):
        self.client.logout()

        response = self.client.post(
            self._url_lire()
        )

        self.assertEqual(
            response.status_code,
            302,
        )

        self.notification.refresh_from_db()

        self.assertIsNone(
            self.notification.lue_le
        )

    # ==================================================
    # LISTE ET ISOLATION
    # ==================================================
    def test_liste_filtre_proprietaire_et_rend_template(self):
        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            200,
        )

        self.assertTemplateUsed(
            response,
            "credit/proprietaire/abonnement_notifications.html",
        )

        self.assertContains(
            response,
            "OFFRE_VISIBLE_COMPTE_1",
        )

        self.assertNotContains(
            response,
            "OFFRE_PRIVEE_COMPTE_2",
        )

        ids = [
            notification.pk
            for notification in response.context["page_obj"]
        ]

        self.assertEqual(
            ids,
            [self.notification.pk],
        )

    def test_get_liste_sans_ecriture_notifications_ni_transactions(self):
        avant_notifications = list(
            NotificationAbonnement.objects
            .order_by("pk")
            .values()
        )

        avant_transactions = list(
            TransactionAbonnement.objects
            .order_by("pk")
            .values()
        )

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            200,
        )

        self.assertEqual(
            avant_notifications,
            list(
                NotificationAbonnement.objects
                .order_by("pk")
                .values()
            ),
        )

        self.assertEqual(
            avant_transactions,
            list(
                TransactionAbonnement.objects
                .order_by("pk")
                .values()
            ),
        )

    def test_liste_refuse_post(self):
        response = self.client.post(self.url)

        self.assertEqual(
            response.status_code,
            405,
        )

    # ==================================================
    # MÉTHODES HTTP ET CSRF
    # ==================================================
    def test_action_lecture_refuse_get(self):
        response = self.client.get(
            self._url_lire()
        )

        self.assertEqual(
            response.status_code,
            405,
        )

        self.notification.refresh_from_db()

        self.assertIsNone(
            self.notification.lue_le
        )

    def test_csrf_obligatoire(self):
        client = Client(
            enforce_csrf_checks=True
        )

        self._connecter(client)

        response = client.post(
            self._url_lire()
        )

        self.assertEqual(
            response.status_code,
            403,
        )

        self.notification.refresh_from_db()

        self.assertIsNone(
            self.notification.lue_le
        )

    def test_csrf_valide_autorise_lecture(self):
        client = Client(
            enforce_csrf_checks=True
        )

        self._connecter(client)

        response = client.get(self.url)

        self.assertEqual(
            response.status_code,
            200,
        )

        token = client.cookies[
            settings.CSRF_COOKIE_NAME
        ].value

        response = client.post(
            self._url_lire(),
            {
                "csrfmiddlewaretoken": token,
            },
        )

        self.assertRedirects(
            response,
            self.url,
            fetch_redirect_response=False,
        )

        self.notification.refresh_from_db()

        self.assertIsNotNone(
            self.notification.lue_le
        )

    # ==================================================
    # MARQUAGE COMME LU
    # ==================================================
    def test_post_marque_uniquement_notification_cible(self):
        avant_transactions = list(
            TransactionAbonnement.objects
            .order_by("pk")
            .values()
        )

        response = self.client.post(
            self._url_lire()
        )

        self.assertRedirects(
            response,
            self.url,
            fetch_redirect_response=False,
        )

        self.notification.refresh_from_db()
        self.autre_notification.refresh_from_db()

        self.assertIsNotNone(
            self.notification.lue_le
        )

        self.assertIsNone(
            self.autre_notification.lue_le
        )

        self.assertEqual(
            avant_transactions,
            list(
                TransactionAbonnement.objects
                .order_by("pk")
                .values()
            ),
        )

    def test_deux_posts_conservent_premiere_date(self):
        self.client.post(
            self._url_lire()
        )

        self.notification.refresh_from_db()

        premiere_date = self.notification.lue_le

        self.assertIsNotNone(
            premiere_date
        )

        self.client.post(
            self._url_lire()
        )

        self.notification.refresh_from_db()

        self.assertEqual(
            self.notification.lue_le,
            premiere_date,
        )

    def test_notification_autre_proprietaire_refusee(self):
        response = self.client.post(
            self._url_lire(
                self.autre_notification
            )
        )

        self.assertEqual(
            response.status_code,
            404,
        )

        self.autre_notification.refresh_from_db()

        self.assertIsNone(
            self.autre_notification.lue_le
        )

    def test_notification_inconnue_refusee(self):
        url = reverse(
            "proprietaire_abonnement:notification_lire",
            kwargs={
                "pk": uuid4(),
            },
        )

        response = self.client.post(url)

        self.assertEqual(
            response.status_code,
            404,
        )

    def test_redirection_fixe_ignore_next_exterieur(self):
        response = self.client.post(
            self._url_lire()
            + "?next=https://exemple.invalid/",
            {
                "next": "https://exemple.invalid/",
            },
        )

        self.assertRedirects(
            response,
            self.url,
            fetch_redirect_response=False,
        )

    # ==================================================
    # COMPTEUR ET ÉTAT VIDE
    # ==================================================
    def test_compteur_non_lues_limite_au_proprietaire(self):
        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            200,
        )

        self.assertEqual(
            response.context["nombre_non_lues"],
            1,
        )

        self.client.post(
            self._url_lire()
        )

        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            200,
        )

        self.assertEqual(
            response.context["nombre_non_lues"],
            0,
        )

        self.autre_notification.refresh_from_db()

        self.assertIsNone(
            self.autre_notification.lue_le
        )

    def test_compte_sans_notification_affiche_etat_vide(self):
        self.notification.delete()

        response = self.client.get(self.url)

        self.assertContains(
            response,
            "Aucune notification",
        )

        self.assertEqual(
            response.context["nombre_non_lues"],
            0,
        )

        self.assertEqual(
            response.context["page_obj"].paginator.count,
            0,
        )

    # ==================================================
    # PAGINATION
    # ==================================================
    def test_pagination_20_et_ordre_decroissant(self):
        for index in range(20):
            paiement = self._transaction(
                self.proprietaire,
                f"Offre pagination {index}",
            )

            NotificationAbonnement.objects.create(
                transaction=paiement,
                type_notification=(
                    TypeNotificationAbonnement
                    .VERIFICATION_REQUISE
                ),
            )

        attendus = list(
            NotificationAbonnement.objects
            .filter(
                transaction__proprietaire=self.proprietaire,
            )
            .order_by("-cree_le", "-pk")
            .values_list("pk", flat=True)
        )

        response_premiere = self.client.get(
            self.url
        )

        response_seconde = self.client.get(
            self.url,
            {
                "page": 2,
            },
        )

        self.assertEqual(
            response_premiere.status_code,
            200,
        )

        self.assertEqual(
            response_seconde.status_code,
            200,
        )

        premiere = response_premiere.context["page_obj"]
        seconde = response_seconde.context["page_obj"]

        self.assertEqual(
            premiere.paginator.count,
            21,
        )

        self.assertEqual(
            [
                notification.pk
                for notification in premiere
            ],
            attendus[:20],
        )

        self.assertEqual(
            [
                notification.pk
                for notification in seconde
            ],
            attendus[20:],
        )

    def test_page_invalide_reste_consultable(self):
        for page in (
            "invalide",
            "9999",
            "-1",
        ):
            with self.subTest(page=page):
                response = self.client.get(
                    self.url,
                    {
                        "page": page,
                    },
                )

                self.assertEqual(
                    response.status_code,
                    200,
                )

    # ==================================================
    # NAVIGATION ET AFFICHAGE
    # ==================================================
    def test_navigation_notifications_seul_onglet_actif(self):
        response = self.client.get(self.url)

        self.assertEqual(
            response.status_code,
            200,
        )

        parser = OngletsParser()

        parser.feed(
            response.content.decode(
                response.charset
            )
        )

        self.assertEqual(
            parser.actifs,
            [self.url],
        )

    def test_bouton_lecture_disparait_apres_post(self):
        self.assertContains(
            self.client.get(self.url),
            "Marquer comme lue",
        )

        response = self.client.post(
            self._url_lire()
        )

        self.assertRedirects(
            response,
            self.url,
            fetch_redirect_response=False,
        )

        self.assertNotContains(
            self.client.get(self.url),
            "Marquer comme lue",
        )
