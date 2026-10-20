"""Intégration des pages réelles, actions désactivées explicitement.

Les méthodes, protections de session et absences de mutation sont vérifiées.
Aucun appel réseau n'est autorisé.
"""
import uuid
from decimal import Decimal
from html.parser import HTMLParser
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import NoReverseMatch, resolve, reverse
from django.utils import timezone
from django.utils.html import strip_tags

from credit.models import (
    Abonnement, EnvironnementPaiementAbonnement, EvenementIPNAbonnement,
    NotificationAbonnement, OffreAbonnement, ParametresAbonnement, Proprietaire,
    StatutTransactionAbonnement, TransactionAbonnement, TypeOffreAbonnement,
)
from credit.views import PREUVE_CONNEXION


class LecteurActionsTransaction(HTMLParser):
    def __init__(self):
        super().__init__()
        self.formulaires = []
        self.champs_moyen = []
        self.liens = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "form":
            self.formulaires.append(attrs.get("action", ""))
        if tag in {"input", "select"} and attrs.get("name") == "moyen_paiement":
            self.champs_moyen.append(attrs)
        if tag == "a":
            self.liens.append(attrs.get("href", ""))


@override_settings(
    USE_TZ=True, TIME_ZONE="Africa/Dakar", PAYDUNYA_MODE="test",
    PAYDUNYA_ENABLED=False, PAYDUNYA_TEST_ATTRIBUTION_ENABLED=False,
)
class ProprietaireTransactionAbonnementViewsTests(TestCase):
    def setUp(self):
        self.maintenant = timezone.now()
        self.utilisateur = get_user_model().objects.create_user(
            username="transaction_proprietaire", password=None,
        )
        self.proprietaire = Proprietaire.objects.create(
            utilisateur=self.utilisateur, nom="Propriétaire transaction",
            email="transaction-proprietaire@example.com",
            email_verifie_le=self.maintenant, actif=True,
        )
        autre_user = get_user_model().objects.create_user(
            username="transaction_autre", password=None,
        )
        self.autre = Proprietaire.objects.create(
            utilisateur=autre_user, nom="Autre propriétaire transaction",
            email="transaction-autre@example.com",
            email_verifie_le=self.maintenant, actif=True,
        )
        self.parametres, _ = ParametresAbonnement.objects.update_or_create(
            pk=1, defaults={"renouvellement_anticipe_autorise": True},
        )
        self.offre = OffreAbonnement.objects.create(
            code="mensuelle-test-vues-transaction",
            nom="Offre mensuelle test transaction",
            type_offre=TypeOffreAbonnement.MENSUELLE,
            prix=Decimal("3000"), active=True,
        )
        self.url_abonnement = reverse("proprietaire_abonnement:detail")
        self.url_offres = reverse("proprietaire_abonnement:offres")
        for cible in ("httpx.Client", "requests.sessions.Session.request"):
            garde = patch(cible, side_effect=AssertionError(
                "Aucun reseau pendant ces tests"))
            mock = garde.start()
            self.addCleanup(garde.stop)
            self.addCleanup(mock.assert_not_called)
        self._connecter()

    def _connecter(self):
        self.client.force_login(self.utilisateur)
        session = self.client.session
        session[PREUVE_CONNEXION] = {
            "utilisateur_id": str(self.utilisateur.pk),
            "email": self.proprietaire.email,
            "email_verifie_le": self.proprietaire.email_verifie_le.isoformat(),
        }
        session.save()

    def _transaction(self, proprietaire=None, **options):
        valeurs = {
            "proprietaire": proprietaire or self.proprietaire,
            "offre": self.offre,
            "nom_offre_applique": self.offre.nom,
            "type_offre_applique": self.offre.type_offre,
            "montant": self.offre.prix,
            "devise": "XOF",
            "environnement": EnvironnementPaiementAbonnement.TEST,
            "statut": StatutTransactionAbonnement.PREPAREE,
        }
        valeurs.update(options)
        return TransactionAbonnement.objects.create(**valeurs)

    def _url_detail(self, paiement):
        return reverse("proprietaire_abonnement:transaction_detail", kwargs={"pk": paiement.pk})

    def _etat_base(self):
        return [list(modele.objects.order_by("pk").values()) for modele in (
            Proprietaire, OffreAbonnement, ParametresAbonnement, Abonnement,
            TransactionAbonnement, NotificationAbonnement, EvenementIPNAbonnement,
        )]

    def _texte_page(self, response):
        return " ".join(strip_tags(response.content.decode(response.charset)).split())

    def _routes_actions(self, paiement):
        return {
            "transaction_preparer": reverse("proprietaire_abonnement:transaction_preparer"),
            **{
                nom: reverse(f"proprietaire_abonnement:{nom}", kwargs={
                             "pk": paiement.pk})
                for nom in (
                    "transaction_choisir_moyen", "transaction_lancer_paiement",
                    "transaction_verifier", "transaction_retour", "transaction_annulation",
                )
            },
        }

    def test_detail_propre_consultable_sans_mutation(self):
        paiement = self._transaction()
        avant = self._etat_base()
        response = self.client.get(self._url_detail(paiement))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response, "credit/proprietaire/abonnement_transaction.html")
        self.assertEqual(response.context["paiement"].pk, paiement.pk)
        self.assertContains(response, paiement.nom_offre_applique)
        self.assertEqual(self._etat_base(), avant)

    def test_detail_desactive_toutes_actions_paiement(self):
        response = self.client.get(self._url_detail(self._transaction()))
        self.assertEqual(response.status_code, 200)
        for cle in (
            "moyen_modifiable", "lancement_disponible", "paiement_disponible",
            "verification_disponible", "lien_paiement_disponible",
        ):
            self.assertIs(response.context[cle], False)

    def test_detail_conserve_tarif_si_catalogue_change(self):
        paiement = self._transaction()
        self.offre.nom = "NOUVEAU-NOM-CATALOGUE"
        self.offre.prix = Decimal("9000")
        self.offre.save(update_fields=["nom", "prix"])
        avant = self._etat_base()
        response = self.client.get(self._url_detail(paiement))
        self.assertContains(response, paiement.nom_offre_applique)
        self.assertNotContains(response, "NOUVEAU-NOM-CATALOGUE")
        paiement.refresh_from_db()
        self.assertEqual(paiement.montant, Decimal("3000"))
        self.assertEqual(self._etat_base(), avant)

    def test_parametres_get_ne_modifient_pas_transaction(self):
        paiement = self._transaction()
        avant = self._etat_base()
        response = self.client.get(self._url_detail(paiement), {
            "proprietaire_id": self.autre.pk, "montant": "1", "statut": "payee",
            "abonnement_id": "1", "environnement": "production",
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["paiement"].proprietaire_id, self.proprietaire.pk)
        self.assertEqual(self._etat_base(), avant)

    def test_transaction_a_verifier_reste_inchangee(self):
        paiement = self._transaction(
            a_verifier=True, motif_verification="Controle de test.")
        avant = self._etat_base()
        response = self.client.get(self._url_detail(paiement))
        self.assertEqual(response.status_code, 200)
        texte = self._texte_page(response)
        self.assertIn("Une vérification est nécessaire.", texte)
        self.assertIn(
            "Contactez l’administration sans effectuer de nouveau paiement.", texte)
        self.assertTrue(response.context["paiement"].a_verifier)
        self.assertEqual(self._etat_base(), avant)

    def test_transaction_payee_sans_periode_ne_declenche_attribution(self):
        paiement = self._transaction(
            statut=StatutTransactionAbonnement.PAYEE,
            paiement_confirme_le=self.maintenant,
        )
        avant = self._etat_base()
        with patch("credit.proprietaire_transaction_abonnement_views.attribuer_periode_transaction_test") as attribuer:
            response = self.client.get(self._url_detail(paiement))
        self.assertEqual(response.status_code, 200)
        texte = self._texte_page(response)
        self.assertIn(
            "Paiement confirmé, mais aucune période n’est encore rattachée.", texte)
        self.assertIn("ne refaites pas le paiement", texte)
        attribuer.assert_not_called()
        self.assertEqual(self._etat_base(), avant)

    def test_detail_etranger_retourne_404(self):
        paiement = self._transaction(
            self.autre, nom_offre_applique="OFFRE-ETRANGERE-CONFIDENTIELLE")
        avant = self._etat_base()
        response = self.client.get(self._url_detail(paiement))
        self.assertNotContains(
            response, "OFFRE-ETRANGERE-CONFIDENTIELLE", status_code=404)
        self.assertEqual(self._etat_base(), avant)

    def test_detail_inexistant_retourne_404(self):
        avant = self._etat_base()
        response = self.client.get(reverse(
            "proprietaire_abonnement:transaction_detail", kwargs={"pk": uuid.uuid4()},
        ))
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self._etat_base(), avant)

    def test_anonyme_redirige_vers_connexion(self):
        url = self._url_detail(self._transaction())
        self.client.logout()
        avant = self._etat_base()
        self.assertRedirects(
            self.client.get(url), f"{reverse('credit:connexion')}?next={url}",
            fetch_redirect_response=False,
        )
        self.assertEqual(self._etat_base(), avant)

    def test_detail_sans_preuve_refuse(self):
        paiement = self._transaction()
        session = self.client.session
        session.pop(PREUVE_CONNEXION, None)
        session.save()
        avant = self._etat_base()
        self.assertEqual(self.client.get(
            self._url_detail(paiement)).status_code, 403)
        self.assertEqual(self._etat_base(), avant)

    def test_detail_preuve_falsifiee_refuse(self):
        paiement = self._transaction()
        session = self.client.session
        preuve = session[PREUVE_CONNEXION]
        preuve["utilisateur_id"] = str(self.autre.utilisateur_id)
        session[PREUVE_CONNEXION] = preuve
        session.save()
        avant = self._etat_base()
        self.assertEqual(self.client.get(
            self._url_detail(paiement)).status_code, 403)
        self.assertEqual(self._etat_base(), avant)

    def test_proprietaire_desactive_refuse_consultation(self):
        paiement = self._transaction()
        self.proprietaire.actif = False
        self.proprietaire.save(update_fields=["actif"])
        avant = self._etat_base()
        self.assertEqual(self.client.get(
            self._url_detail(paiement)).status_code, 403)
        self.assertEqual(self._etat_base(), avant)

    def test_detail_refuse_methodes_ecriture(self):
        paiement = self._transaction()
        avant = self._etat_base()
        for methode in ("post", "put", "patch", "delete"):
            with self.subTest(methode=methode):
                self.assertEqual(getattr(self.client, methode)(
                    self._url_detail(paiement)).status_code, 405)
        self.assertEqual(self._etat_base(), avant)

    def test_detail_sans_formulaire_ni_lien_action_paiement_si_desactive(self):
        paiement = self._transaction()
        response = self.client.get(self._url_detail(paiement))
        self.assertEqual(response.status_code, 200)
        lecteur = LecteurActionsTransaction()
        lecteur.feed(response.content.decode(response.charset))
        self.assertEqual(lecteur.champs_moyen, [])
        for url in self._routes_actions(paiement).values():
            self.assertNotIn(url, lecteur.formulaires)
            self.assertNotIn(url, lecteur.liens)
        texte = self._texte_page(response)
        self.assertNotIn("Continuer vers PayDunya", texte)
        self.assertNotIn("Procéder au paiement", texte)
        self.assertNotIn("Reprendre le paiement", texte)
        self.assertNotIn("Vérifier le paiement", texte)
        self.assertNotIn("Enregistrer ma préférence", texte)
        self.assertFalse(response.context["paiement_disponible"])

    def test_detail_conserve_liens_consultation(self):
        response = self.client.get(self._url_detail(self._transaction()))
        self.assertEqual(response.status_code, 200)
        lecteur = LecteurActionsTransaction()
        lecteur.feed(response.content.decode(response.charset))
        self.assertIn(self.url_offres, lecteur.liens)
        self.assertIn(self.url_abonnement, lecteur.liens)

    def test_page_offres_ne_cree_pas_de_transaction(self):
        avant = self._etat_base()
        response = self.client.get(self.url_offres, {"offre": self.offre.code})
        self.assertEqual(response.status_code, 200)
        lecteur = LecteurActionsTransaction()
        lecteur.feed(response.content.decode(response.charset))
        self.assertFalse(response.context["preparation_disponible"])
        self.assertNotIn(
            reverse("proprietaire_abonnement:transaction_preparer"), lecteur.formulaires)
        self.assertEqual(self._etat_base(), avant)

    def test_noms_routes_actuels_et_anciens_alias(self):
        paiement = self._transaction()
        self.assertEqual(len(self._routes_actions(paiement)), 6)
        for ancien in ("paiement_retour", "paiement_annulation", "paiement_verifier"):
            with self.subTest(ancien=ancien):
                with self.assertRaises(NoReverseMatch):
                    reverse(f"proprietaire_abonnement:{ancien}", kwargs={
                            "pk": paiement.pk})

    def test_chemins_actuels_resolus_vers_bonnes_vues(self):
        for nom, url in self._routes_actions(self._transaction()).items():
            with self.subTest(nom=nom):
                resultat = resolve(url)
                self.assertEqual(resultat.view_name,
                                 f"proprietaire_abonnement:{nom}")
                self.assertEqual(resultat.func.__name__, "proprietaire_" + nom)

    def test_actions_desactivees_et_retours_sans_mutation(self):
        paiement = self._transaction()
        avant = self._etat_base()
        for nom, url in self._routes_actions(paiement).items():
            retour = nom in {"transaction_retour", "transaction_annulation"}
            for methode in ("get", "post"):
                with self.subTest(nom=nom, methode=methode):
                    attendu = (200 if methode == "get" else 405) if retour else (
                        405 if methode == "get" else 503)
                    self.assertEqual(getattr(self.client, methode)(
                        url).status_code, attendu)
                    self.assertEqual(self._etat_base(), avant)
