from django.core.exceptions import PermissionDenied
from django.test import SimpleTestCase, override_settings
from django.urls import get_resolver, path, reverse

from config.urls import (
    handler403,
    urlpatterns as urlpatterns_projet,
)
from credit.erreur_views import acces_refuse


def _declencher_refus(request):
    """Déclenche un refus uniquement dans la configuration de test."""

    raise PermissionDenied(
        request.GET.get("motif", ""),
    )


urlpatterns = [
    path(
        "__tests__/acces-refuse/",
        _declencher_refus,
        name="test_acces_refuse",
    ),
    *urlpatterns_projet,
]


@override_settings(
    ROOT_URLCONF=__name__,
    DEBUG=False,
    ALLOWED_HOSTS=["testserver"],
)
class AccesRefuseViewsTests(SimpleTestCase):
    """Teste la page explicative et le branchement du gestionnaire 403."""

    def _refus(self, motif):
        response = self.client.get(
            reverse("test_acces_refuse"),
            {"motif": motif},
        )

        self.assertEqual(response.status_code, 403)

        self.assertTemplateUsed(
            response,
            "credit/erreurs/acces_refuse.html",
        )

        self.assertTemplateNotUsed(
            response,
            "credit/base.html",
        )

        self.assertNotContains(
            response,
            "403 Forbidden",
            status_code=403,
        )

        self.assertNotContains(
            response,
            "Traceback",
            status_code=403,
        )

        self.assertNotContains(
            response,
            'class="sidebar"',
            status_code=403,
        )

        return response

    def _verifier_bouton(self, response, *, route, libelle):
        self.assertContains(
            response,
            f'href="{reverse(route)}"',
            status_code=403,
        )

        self.assertContains(
            response,
            libelle,
            status_code=403,
        )

        self.assertEqual(
            response.context["url_action"],
            reverse(route),
        )

        self.assertEqual(
            response.context["libelle_action"],
            libelle,
        )

    def test_gestionnaire_enregistre_dans_configuration_projet(self):
        with self.settings(ROOT_URLCONF="config.urls"):
            gestionnaire = get_resolver().resolve_error_handler(
                "403",
            )

        self.assertIs(gestionnaire, acces_refuse)

    def test_refus_ecriture_explique_conditions_et_retour(self):
        motif = (
            "Les écritures métier sont indisponibles pour cet espace. "
            "Un compte propriétaire actif, un e-mail vérifié "
            "et une période d'abonnement en cours "
            "ou en grâce sont nécessaires."
        )

        response = self._refus(motif)

        self.assertContains(
            response,
            "Les écritures sont temporairement indisponibles",
            status_code=403,
        )

        self.assertContains(
            response,
            "un abonnement",
            status_code=403,
        )

        self.assertContains(
            response,
            "vous pouvez continuer à consulter vos données",
            status_code=403,
        )

        self._verifier_bouton(
            response,
            route="credit:tableau_de_bord",
            libelle="Retour au tableau de bord",
        )

    def test_refus_connexion_propose_reconnexion(self):
        motifs = (
            "Une connexion est obligatoire.",
            "Reconnectez-vous et validez le code reçu par email.",
            "Votre vérification n'est plus valable. Reconnectez-vous.",
        )

        for motif in motifs:
            with self.subTest(motif=motif):
                response = self._refus(motif)

                self.assertContains(
                    response,
                    "Veuillez confirmer votre connexion",
                    status_code=403,
                )

                self.assertContains(
                    response,
                    "reçu par email",
                    status_code=403,
                )

                self._verifier_bouton(
                    response,
                    route="credit:connexion",
                    libelle="Se reconnecter",
                )

    def test_refus_email_explique_verification(self):
        response = self._refus(
            "Votre adresse email doit être vérifiée.",
        )

        self.assertContains(
            response,
            "Votre email doit être vérifié",
            status_code=403,
        )

        self.assertContains(
            response,
            "Reprenez le parcours de connexion.",
            status_code=403,
        )

        self._verifier_bouton(
            response,
            route="credit:connexion",
            libelle="Retour à la connexion",
        )

    def test_refus_espace_explique_indisponibilite(self):
        motifs = (
            "Cet espace propriétaire est indisponible.",
            "Aucun espace propriétaire n'est associé à ce compte.",
            "Votre accès à cet espace est désactivé.",
        )

        for motif in motifs:
            with self.subTest(motif=motif):
                response = self._refus(motif)

                self.assertContains(
                    response,
                    "Votre espace est indisponible",
                    status_code=403,
                )

                self.assertContains(
                    response,
                    "Contactez l’administrateur",
                    status_code=403,
                )

                self._verifier_bouton(
                    response,
                    route="credit:connexion",
                    libelle="Retour à la connexion",
                )

    def test_motif_inconnu_ne_divulgue_pas_details(self):
        motif = (
            "DETAIL_CONFIDENTIEL_TEST "
            "<script>alert('secret')</script>"
        )

        response = self._refus(motif)

        self.assertContains(
            response,
            "Cette opération n’est pas autorisée",
            status_code=403,
        )

        self.assertNotContains(
            response,
            "DETAIL_CONFIDENTIEL_TEST",
            status_code=403,
        )

        self.assertNotContains(
            response,
            "<script>",
            status_code=403,
        )

        self._verifier_bouton(
            response,
            route="credit:connexion",
            libelle="Accéder à la connexion",
        )

    def test_refus_sans_motif_affiche_message_generique(self):
        response = self._refus("")

        self.assertContains(
            response,
            "Cette opération n’est pas autorisée",
            status_code=403,
        )

        self.assertContains(
            response,
            "Votre accès actuel ne permet pas d’effectuer",
            status_code=403,
        )

        self._verifier_bouton(
            response,
            route="credit:connexion",
            libelle="Accéder à la connexion",
        )

    def test_page_refus_interdit_mise_en_cache(self):
        response = self._refus(
            "Reconnectez-vous et validez le code reçu par email.",
        )

        self.assertIn("Cache-Control", response)

        directives = {
            directive.strip()
            for directive in response["Cache-Control"].split(",")
        }

        self.assertTrue(
            {"no-cache", "no-store", "must-revalidate", "private"}
            .issubset(directives)
        )