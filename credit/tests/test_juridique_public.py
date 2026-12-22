"""Tests des pages juridiques publiques et de la page regroupée."""

from django.test import SimpleTestCase, override_settings
from django.urls import reverse

from credit.juridique_views import DOCUMENTS


@override_settings(ALLOWED_HOSTS=["testserver"])
class JuridiquePublicTests(SimpleTestCase):
    def url(self, document):
        return reverse(
            "credit:document_juridique",
            kwargs={"document": document},
        )

    def test_documents_accessibles_sans_connexion(self):
        for slug, document in DOCUMENTS.items():
            with self.subTest(document=slug):
                reponse = self.client.get(self.url(slug))

                self.assertEqual(reponse.status_code, 200)
                self.assertContains(reponse, document["titre"])
                self.assertContains(
                    reponse,
                    "Document préparatoire",
                )
                self.assertContains(
                    reponse,
                    'name="robots" content="noindex"',
                )

    def test_document_inconnu_retourne_404(self):
        reponse = self.client.get(self.url("inconnu"))

        self.assertEqual(reponse.status_code, 404)

    def test_textes_sans_liens_markdown(self):
        urls = [
            self.url(slug)
            for slug in DOCUMENTS
        ]
        urls.append(
            reverse("credit:informations_publiques"),
        )

        for url in urls:
            with self.subTest(url=url):
                reponse = self.client.get(url)

                self.assertNotContains(
                    reponse,
                    "[creditprogestion@gmail.com]",
                )
                self.assertNotContains(
                    reponse,
                    "](mailto:",
                )

    def test_post_refuse(self):
        reponse = self.client.post(self.url("cgu"))

        self.assertEqual(reponse.status_code, 405)

    def test_head_accepte(self):
        reponse = self.client.head(self.url("cgu"))

        self.assertEqual(reponse.status_code, 200)

    def test_coordonnees_exploitant_presentes(self):
        urls = (
            self.url("mentions-legales"),
            reverse("credit:informations_publiques"),
        )

        for url in urls:
            with self.subTest(url=url):
                reponse = self.client.get(url)

                self.assertContains(
                    reponse,
                    "MAMADOU SALIOU SOW",
                )
                self.assertContains(
                    reponse,
                    "Dakar, Castors, rue A, Sénégal",
                )
                self.assertContains(
                    reponse,
                    "creditprogestion@gmail.com",
                )
                self.assertContains(
                    reponse,
                    "+221 78 117 68 83",
                )

    def test_accueil_contient_liens_juridiques(self):
        reponse = self.client.get(
            reverse("credit:accueil_public"),
        )
        url_informations = reverse(
            "credit:informations_publiques",
        )

        liens = (
            ("abonnement", "Abonnement"),
            ("remboursement", "Remboursement"),
            ("confidentialite", "Confidentialité"),
            ("mentions-legales", "Contact"),
        )

        for ancre, libelle in liens:
            with self.subTest(ancre=ancre):
                self.assertContains(
                    reponse,
                    (
                        f'<a href="{url_informations}#{ancre}">'
                        f"{libelle}</a>"
                    ),
                    html=True,
                    count=1,
                )

        for slug in DOCUMENTS:
            with self.subTest(ancienne_page=slug):
                self.assertNotContains(
                    reponse,
                    f'href="{self.url(slug)}"',
                )

    def test_page_informations_accessible_sans_connexion(self):
        reponse = self.client.get(
            reverse("credit:informations_publiques"),
        )

        self.assertEqual(reponse.status_code, 200)
        self.assertTemplateUsed(
            reponse,
            "credit/public/informations.html",
        )
        self.assertContains(
            reponse,
            "Document préparatoire",
        )
        self.assertContains(
            reponse,
            'name="robots" content="noindex"',
        )

        for ancre in (
            "mentions-legales",
            "abonnement",
            "remboursement",
            "confidentialite",
        ):
            with self.subTest(ancre=ancre):
                self.assertContains(
                    reponse,
                    f'id="{ancre}"',
                    count=1,
                )

    def test_page_informations_post_refuse(self):
        reponse = self.client.post(
            reverse("credit:informations_publiques"),
        )

        self.assertEqual(reponse.status_code, 405)

    def test_page_informations_head_accepte(self):
        reponse = self.client.head(
            reverse("credit:informations_publiques"),
        )

        self.assertEqual(reponse.status_code, 200)
