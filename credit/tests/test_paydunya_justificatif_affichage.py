"""Contrôle local des reçus et rendu du vrai template de transaction.

Aucune base ni API. Le parent et la navigation sont remplacés par des coquilles.
Les contrôles de liens ne remplacent pas une vérification de mise en page.
"""
from decimal import Decimal
from html.parser import HTMLParser
from types import SimpleNamespace
from uuid import UUID

from django.template import Context, Engine
from django.template.loader import get_template
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django.utils.html import strip_tags

from credit.models import MoyenPaiementAbonnement, StatutTransactionAbonnement
from credit.proprietaire_transaction_abonnement_views import _url_recu_affichable

TOKEN = "test_justificatif_local"
URL_RECU = f"https://app.paydunya.com/sandbox-checkout/receipt/pdf/{TOKEN}.pdf"


def paiement_fictif(**changements):
    valeurs = {
        "pk": UUID("12345678-1234-5678-1234-567812345678"),
        "environnement": "test",
        "statut": StatutTransactionAbonnement.PAYEE,
        "paiement_confirme_le": timezone.now(),
        "derniere_verification_reussie_le": timezone.now(),
        "statut_prestataire": "completed",
        "dernier_code_prestataire": "00",
        "devise": "XOF",
        "montant": Decimal("1000"),
        "montant_verifie": Decimal("1000"),
        "a_verifier": False,
        "creation_resultat_incertain": False,
        "reference_prestataire": TOKEN,
        "url_recu": URL_RECU,
        "url_paiement": "",
        "nom_offre_applique": "Offre fictive de test",
        "cree_le": timezone.now(),
        "moyen_paiement": "",
        "abonnement": None,
        "get_statut_display": "Payee",
        "get_environnement_display": "Test",
        "get_type_offre_applique_display": "Mensuelle",
        "get_moyen_paiement_display": "",
    }
    valeurs.update(changements)
    return SimpleNamespace(**valeurs)


class ControleJustificatifTests(SimpleTestCase):
    def test_absence_transaction(self):
        self.assertEqual(_url_recu_affichable(None), "")

    def test_deux_domaines_exactement_autorises(self):
        for domaine in ("paydunya.com", "app.paydunya.com"):
            with self.subTest(domaine=domaine):
                url = f"https://{domaine}/sandbox-checkout/receipt/pdf/{TOKEN}.pdf"
                self.assertEqual(_url_recu_affichable(
                    paiement_fictif(url_recu=url)), url)

    def test_url_non_conforme_masquee(self):
        urls = [
            "", None, 42,
            f"http://app.paydunya.com/sandbox-checkout/receipt/pdf/{TOKEN}.pdf",
            f"https://paydunya.com.exemple.invalid/sandbox-checkout/receipt/pdf/{TOKEN}.pdf",
            f"https://app.paydunya.com@exemple.invalid/sandbox-checkout/receipt/pdf/{TOKEN}.pdf",
            f"https://app.paydunya.com:444/sandbox-checkout/receipt/pdf/{TOKEN}.pdf",
            f"https://app.paydunya.com/sandbox-checkout/receipt/pdf/{TOKEN}.pdf?autre=1",
            f"https://app.paydunya.com/sandbox-checkout/receipt/pdf/{TOKEN}.pdf#fragment",
            "https://app.paydunya.com/sandbox-checkout/receipt/pdf/test_autre.pdf",
            "javascript:alert(1)",
            " " + URL_RECU,
        ]
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(_url_recu_affichable(
                    paiement_fictif(url_recu=url)), "")

    def test_token_invalide_masque(self):
        for token in (None, "", "live_autre", "test_avec/espace", "test_" + "a" * 256):
            with self.subTest(token=token):
                self.assertEqual(_url_recu_affichable(
                    paiement_fictif(reference_prestataire=token)), "")

    def test_etats_non_payes_masques(self):
        for statut in ("preparee", "creation_en_cours", "en_attente", "echouee", "annulee"):
            with self.subTest(statut=statut):
                self.assertEqual(_url_recu_affichable(
                    paiement_fictif(statut=statut)), "")

    def test_conditions_verification_manquantes_masquent(self):
        cas = [
            {"environnement": "production"},
            {"paiement_confirme_le": None},
            {"derniere_verification_reussie_le": None},
            {"statut_prestataire": "pending"},
            {"dernier_code_prestataire": "01"},
            {"devise": "EUR"},
            {"montant_verifie": None},
            {"montant_verifie": Decimal("999")},
        ]
        for changements in cas:
            with self.subTest(changements=changements):
                self.assertEqual(_url_recu_affichable(
                    paiement_fictif(**changements)), "")

    def test_anomalies_masquent_sans_effacer_url(self):
        for champ in ("a_verifier", "creation_resultat_incertain"):
            with self.subTest(champ=champ):
                paiement = paiement_fictif(**{champ: True})
                self.assertEqual(_url_recu_affichable(paiement), "")
                self.assertEqual(paiement.url_recu, URL_RECU)

    @override_settings(PAYDUNYA_ENABLED=False, PAYDUNYA_TEST_ATTRIBUTION_ENABLED=False)
    def test_recu_reste_consultable_actions_desactivees(self):
        self.assertEqual(_url_recu_affichable(paiement_fictif()), URL_RECU)

    def test_recu_independant_attribution_periode(self):
        paiement = paiement_fictif(abonnement=None)
        self.assertEqual(_url_recu_affichable(paiement), URL_RECU)
        self.assertIsNone(paiement.abonnement)


class LecteurJustificatif(HTMLParser):
    def __init__(self):
        super().__init__()
        self.liens = []
        self.formulaires = []
        self.lien = None
        self.formulaire = None
        self.select = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a":
            self.lien = {"attrs": attrs, "texte": []}
            self.liens.append(self.lien)
        elif tag == "form":
            self.formulaire = {"attrs": attrs, "inputs": [], "selects": []}
            self.formulaires.append(self.formulaire)
        elif tag == "input" and self.formulaire is not None:
            self.formulaire["inputs"].append(attrs)
        elif tag == "select" and self.formulaire is not None:
            self.select = {"attrs": attrs, "options": []}
            self.formulaire["selects"].append(self.select)
        elif tag == "option" and self.select is not None:
            self.select["options"].append(attrs)

    def handle_endtag(self, tag):
        if tag == "a":
            self.lien = None
        elif tag == "select":
            self.select = None
        elif tag == "form":
            self.formulaire = None
            self.select = None

    def handle_data(self, data):
        if self.lien is not None:
            self.lien["texte"].append(data)

    @staticmethod
    def texte_lien(lien):
        return " ".join("".join(lien["texte"]).split())


@override_settings(
    DEBUG=True,
    STATIC_URL="/static/",
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    },
)
class TemplateJustificatifTests(SimpleTestCase):
    def setUp(self):
        source = get_template(
            "credit/proprietaire/abonnement_transaction.html").template.source
        moteur = Engine(
            loaders=[("django.template.loaders.locmem.Loader", {
                "credit/base.html": (
                    "{% block title %}{% endblock %}"
                    "{% block extra_css %}{% endblock %}"
                    "{% block content %}{% endblock %}"
                ),
                "credit/proprietaire/navigation.html": "",
                "transaction_test.html": source,
            })],
            libraries={"static": "django.templatetags.static"},
        )
        self.template = moteur.get_template("transaction_test.html")

    def _rendu(self, paiement=None, **options):
        contexte = {
            "paiement": paiement,
            "erreurs": [],
            "mode_test": True,
            "moyens_paiement": MoyenPaiementAbonnement.choices,
            "url_recu_affichable": _url_recu_affichable(paiement),
            "moyen_modifiable": False,
            "paiement_disponible": False,
            "lancement_disponible": False,
            "lien_paiement_disponible": False,
            "verification_disponible": False,
            "csrf_token": "jeton-fictif-pour-rendu-local",
        }
        contexte.update(options)
        return self.template.render(Context(contexte))

    def _lecteur(self, html):
        lecteur = LecteurJustificatif()
        lecteur.feed(html)
        return lecteur

    def _texte(self, html):
        return " ".join(strip_tags(html).split())

    def test_recu_valide_affiche_lien_protege(self):
        html = self._rendu(paiement_fictif())
        lecteur = self._lecteur(html)
        liens = [lien for lien in lecteur.liens if lien["attrs"].get(
            "href") == URL_RECU]
        self.assertEqual(len(liens), 1)
        lien = liens[0]
        self.assertEqual(lien["attrs"].get("target"), "_blank")
        self.assertEqual(set(lien["attrs"].get("rel", "").split()), {
                         "noopener", "noreferrer"})
        self.assertEqual(lien["attrs"].get("referrerpolicy"), "no-referrer")
        self.assertEqual(lecteur.texte_lien(lien), "Consulter le justificatif")

    def test_url_brute_invalide_non_inseree(self):
        mauvais = "https://exemple.invalid/recu-non-autorise.pdf"
        html = self._rendu(paiement_fictif(url_recu=mauvais))
        self.assertNotIn(mauvais, html)
        self.assertNotIn("Consulter le justificatif", self._texte(html))
        self.assertNotIn(URL_RECU, [lien["attrs"].get("href")
                         for lien in self._lecteur(html).liens])

    def test_payee_sans_recu_message_sans_repaiement(self):
        html = self._rendu(paiement_fictif(url_recu=""))
        texte = self._texte(html)
        self.assertIn("Justificatif indisponible pour le moment.", texte)
        self.assertIn("Aucun nouveau paiement n’est nécessaire.", texte)
        self.assertNotIn("Consulter le justificatif", texte)
        self.assertNotIn(URL_RECU, [lien["attrs"].get("href")
                         for lien in self._lecteur(html).liens])

    def test_preference_formulaire_post_et_option_vide(self):
        paiement = paiement_fictif(statut="preparee", moyen_paiement="")
        html = self._rendu(paiement, paiement_disponible=True,
                           moyen_modifiable=True)
        url = reverse("proprietaire_abonnement:transaction_choisir_moyen", kwargs={
                      "pk": paiement.pk})
        formulaires = [
            formulaire for formulaire in self._lecteur(html).formulaires
            if formulaire["attrs"].get("action") == url
        ]
        self.assertEqual(len(formulaires), 1)
        formulaire = formulaires[0]
        self.assertEqual(formulaire["attrs"].get("method", "").lower(), "post")
        tokens = [champ for champ in formulaire["inputs"]
                  if champ.get("name") == "csrfmiddlewaretoken"]
        self.assertEqual(len(tokens), 1)
        self.assertEqual(tokens[0].get("type"), "hidden")
        self.assertTrue(tokens[0].get("value"))
        selects = [champ for champ in formulaire["selects"]
                   if champ["attrs"].get("name") == "moyen_paiement"]
        self.assertEqual(len(selects), 1)
        options = selects[0]["options"]
        self.assertEqual([option.get("value")
                         for option in options if "selected" in option], [""])
        for valeur, libelle in MoyenPaiementAbonnement.choices:
            with self.subTest(valeur=valeur):
                self.assertIn(str(valeur), [option.get(
                    "value") for option in options])

    def test_actions_desactivees_sans_formulaire_preference(self):
        paiement = paiement_fictif()
        html = self._rendu(paiement)
        self.assertNotIn('name="moyen_paiement"', html)
        self.assertNotIn("Continuer vers PayDunya", html)
        for libelle in ("Procéder au paiement", "Reprendre le paiement", "Vérifier le paiement", "Enregistrer ma préférence"):
            with self.subTest(libelle=libelle):
                self.assertNotIn(libelle, self._texte(html))
        lecteur = self._lecteur(html)
        self.assertIn(URL_RECU, [lien["attrs"].get("href")
                      for lien in lecteur.liens])
        urls_actions = [
            reverse("proprietaire_abonnement:" +
                    nom, kwargs={"pk": paiement.pk})
            for nom in ("transaction_choisir_moyen", "transaction_lancer_paiement", "transaction_verifier")
        ]
        for url in urls_actions:
            self.assertNotIn(url, [formulaire["attrs"].get("action")
                             for formulaire in lecteur.formulaires])
            self.assertNotIn(url, [lien["attrs"].get("href")
                             for lien in lecteur.liens])

    def test_aucune_transaction_rendu_possible(self):
        html = self._rendu()
        self.assertIn("Aucun paiement à afficher", self._texte(html))
        self.assertNotIn("Consulter le justificatif", self._texte(html))
        self.assertNotIn(URL_RECU, [lien["attrs"].get("href")
                         for lien in self._lecteur(html).liens])
