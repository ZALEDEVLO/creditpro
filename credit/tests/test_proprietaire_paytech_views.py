"""Parcours proprietaire PayTech simule ; aucune API ou facture reelle."""
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from credit.models import (
    Abonnement, CommandeAbonnement, OffreAbonnement, ParametresAbonnement,
    Proprietaire, TransactionAbonnement,
)
from credit.paytech_services import ErreurPayTech, lien_paiement
from credit.paytech_lancement_services import lancer_paiement_abonnement_paytech
from credit.transaction_abonnement_services import preparer_transaction_abonnement
from credit import proprietaire_paytech_transaction_views as vues

CONFIG = dict(
    DEBUG=False, PAYTECH_OWNER_FLOW_ENABLED=True, PAYTECH_ENV="prod",
    PAYTECH_ENABLED=True, PAYTECH_PRODUCTION_CONFIRMED=True,
    PAYTECH_API_KEY="cle-factice-parcours", PAYTECH_API_SECRET="secret-factice-parcours",
    PAYTECH_PUBLIC_BASE_URL="https://creditpro.example",
    PAYTECH_IPN_ENABLED=True, PAYTECH_TRAITEMENT_ENABLED=True, PAYTECH_ATTRIBUTION_ENABLED=True,
    PAYDUNYA_ENABLED=False,
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
)
TOKEN = "token_factice_parcours"


def initialiser(test):
    test.utilisateur = get_user_model().objects.create_user(username="parcours-paytech-test", password=None)
    test.proprietaire, _ = Proprietaire.objects.get_or_create(utilisateur=test.utilisateur, defaults={"nom": "Parcours PayTech"})
    test.proprietaire.email = "parcours@example.com"
    test.proprietaire.email_verifie_le = timezone.now()
    test.proprietaire.actif = True
    test.proprietaire.save()
    ParametresAbonnement.objects.get_or_create(pk=1)
    test.offre = OffreAbonnement.objects.create(code="parcours-paytech", nom="Mensuelle", type_offre="mensuelle", prix=Decimal("3000"))
    test.paiement, _ = preparer_transaction_abonnement(
        proprietaire_id=test.proprietaire.pk, offre_code=test.offre.code, prestataire="paytech", environnement="production",
    )


def mettre_en_attente(test):
    test.paiement.statut = "en_attente"
    test.paiement.reference_prestataire = TOKEN
    test.paiement.url_paiement = lien_paiement(TOKEN)
    test.paiement.facture_creee_le = timezone.now()
    test.paiement.save()


def nouvelle_tentative(test, **changements):
    donnees = {nom: getattr(test.paiement, nom) for nom in (
        "proprietaire_id", "offre_id", "commande_id", "nom_offre_applique",
        "type_offre_applique", "montant", "devise", "environnement", "prestataire",
    )}
    donnees.update(changements)
    return TransactionAbonnement.objects.create(**donnees)


@override_settings(**CONFIG)
class ParcoursProprietairePayTechTests(TestCase):
    def setUp(self):
        initialiser(self)
        self.client.force_login(self.utilisateur)
        p = patch.object(vues, "_proprietaire_de_la_requete", return_value=self.proprietaire)
        self.identite = p.start()
        self.addCleanup(p.stop)
        p = patch("httpx.Client", side_effect=AssertionError("API reelle interdite"))
        p.start()
        self.addCleanup(p.stop)

    def url(self, nom, pk=None):
        return reverse("proprietaire_abonnement:" + nom, kwargs={"pk": pk or self.paiement.pk} if nom != "offres" and nom != "transaction_preparer" else None)

    def test_offres_get_sans_ecriture(self):
        nombres = (TransactionAbonnement.objects.count(), CommandeAbonnement.objects.count(), Abonnement.objects.count())
        reponse = self.client.get(self.url("offres"))
        self.assertEqual(reponse.status_code, 200)
        self.assertContains(reponse, "PayTech")
        self.assertNotContains(reponse, "PayDunya")
        self.assertEqual(nombres, (TransactionAbonnement.objects.count(), CommandeAbonnement.objects.count(), Abonnement.objects.count()))

    def test_preparation_explicitement_paytech(self):
        reponse = self.client.post(self.url("transaction_preparer"), {"offre_code": self.offre.code})
        self.assertEqual(reponse.status_code, 302)
        self.assertEqual(TransactionAbonnement.objects.count(), 1)
        self.paiement.refresh_from_db()
        self.assertEqual(self.paiement.prestataire, "paytech")
        self.assertEqual(self.paiement.environnement, "production")

    def test_montant_navigateur_ignore(self):
        self.client.post(self.url("transaction_preparer"), {"offre_code": self.offre.code, "montant": "1", "prestataire": "paydunya", "environnement": "test"})
        self.paiement.refresh_from_db()
        self.assertEqual(self.paiement.montant, Decimal("3000"))
        self.assertEqual(self.paiement.prestataire, "paytech")

    def test_offre_inconnue_refusee(self):
        reponse = self.client.post(self.url("transaction_preparer"), {"offre_code": "inconnue"})
        self.assertEqual(reponse.status_code, 400)
        self.assertEqual(TransactionAbonnement.objects.count(), 1)

    def test_get_action_refuse(self):
        self.assertEqual(self.client.get(self.url("transaction_preparer")).status_code, 405)

    def test_action_sans_csrf_refusee(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.utilisateur)
        self.assertEqual(client.post(self.url("transaction_preparer"), {"offre_code": self.offre.code}).status_code, 403)

    def test_visiteur_anonyme_redirige(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url("transaction_detail")).status_code, 302)
        self.identite.assert_not_called()

    def test_identite_non_autorisee_refusee(self):
        self.identite.side_effect = PermissionDenied("Refus simule")
        self.assertEqual(self.client.get(self.url("transaction_detail")).status_code, 403)

    def test_autre_proprietaire_ne_voit_pas_tentative(self):
        utilisateur = get_user_model().objects.create_user(username="autre-parcours", password=None)
        autre, _ = Proprietaire.objects.get_or_create(utilisateur=utilisateur, defaults={"nom": "Autre"})
        self.identite.return_value = autre
        self.assertEqual(self.client.get(self.url("transaction_detail")).status_code, 404)

    def test_detail_ne_divulgue_pas_token(self):
        mettre_en_attente(self)
        reponse = self.client.get(self.url("transaction_detail"))
        self.assertEqual(reponse.status_code, 200)
        self.assertNotContains(reponse, TOKEN)
        self.assertEqual(reponse["Referrer-Policy"], "no-referrer")
        self.assertIn("no-store", reponse["Cache-Control"])

    def test_historique_lisible_sans_actions(self):
        self.paiement.prestataire = "paydunya"
        self.paiement.save(update_fields=["prestataire"])
        reponse = self.client.get(self.url("transaction_detail"))
        self.assertEqual(reponse.status_code, 200)
        self.assertContains(reponse, "Consultation historique")
        self.assertNotContains(reponse, "Continuer sur PayTech")

    def test_historique_non_verifiable_via_paytech(self):
        self.paiement.prestataire = "paydunya"
        self.paiement.save(update_fields=["prestataire"])
        with patch.object(vues, "verifier_paiement_abonnement_paytech") as verification:
            self.assertEqual(self.client.post(self.url("transaction_verifier")).status_code, 404)
            verification.assert_not_called()

    def test_choix_moyen_explicitement_paytech(self):
        reponse = self.client.post(self.url("transaction_choisir_moyen"), {"moyen_paiement": "wave"})
        self.assertEqual(reponse.status_code, 302)
        self.paiement.refresh_from_db()
        self.assertEqual(self.paiement.moyen_paiement, "wave")

    def test_lancement_utilise_urls_du_serveur(self):
        mettre_en_attente(self)
        with patch.object(vues, "lancer_paiement_abonnement_paytech", return_value=(self.paiement, True)) as lancement:
            reponse = self.client.post(self.url("transaction_lancer_paiement"), {"ipn_url": "https://invalide.example/"})
        self.assertEqual(reponse.status_code, 302)
        self.assertEqual(reponse["Location"], lien_paiement(TOKEN))
        arguments = lancement.call_args.kwargs
        self.assertEqual(arguments["ipn_url"], "https://creditpro.example" + reverse("proprietaire_abonnement:paytech_ipn"))
        self.assertEqual(reponse["Referrer-Policy"], "no-referrer")

    def test_ancienne_facture_ne_peut_pas_etre_relancee(self):
        mettre_en_attente(self)
        nouvelle_tentative(self)
        with patch.object(vues, "lancer_paiement_abonnement_paytech") as lancement:
            self.assertEqual(self.client.post(self.url("transaction_lancer_paiement")).status_code, 400)
            lancement.assert_not_called()

    def test_verification_en_attente_sans_attribution(self):
        mettre_en_attente(self)
        with patch.object(vues, "verifier_paiement_abonnement_paytech", return_value=(self.paiement, False)), patch.object(vues, "attribuer_periode_transaction_paytech") as attribution:
            self.assertEqual(self.client.post(self.url("transaction_verifier")).status_code, 302)
            attribution.assert_not_called()

    def test_verification_payee_appelle_attribution(self):
        mettre_en_attente(self)
        self.paiement.statut = "payee"
        self.paiement.paiement_confirme_le = timezone.now()
        self.paiement.save()
        with patch.object(vues, "verifier_paiement_abonnement_paytech", return_value=(self.paiement, True)), patch.object(vues, "attribuer_periode_transaction_paytech", return_value=(None, True)) as attribution:
            self.assertEqual(self.client.post(self.url("transaction_verifier")).status_code, 302)
            attribution.assert_called_once_with(proprietaire_id=self.proprietaire.pk, transaction_id=self.paiement.pk)

    def test_erreur_verification_ne_debite_pas_et_n_attribue_pas(self):
        mettre_en_attente(self)
        with patch.object(vues, "verifier_paiement_abonnement_paytech", side_effect=ErreurPayTech("consultation_non_aboutie", creation_incertaine=False)), patch.object(vues, "attribuer_periode_transaction_paytech") as attribution:
            self.assertEqual(self.client.post(self.url("transaction_verifier")).status_code, 502)
            attribution.assert_not_called()
        self.assertEqual(Abonnement.objects.count(), 0)

    def test_consultations_trop_rapprochees_refusees(self):
        mettre_en_attente(self)
        self.paiement.derniere_verification_le = timezone.now()
        self.paiement.save(update_fields=["derniere_verification_le"])
        with patch.object(vues, "verifier_paiement_abonnement_paytech") as verification:
            self.assertEqual(self.client.post(self.url("transaction_verifier")).status_code, 429)
            verification.assert_not_called()

    def test_retour_navigateur_ne_confirme_pas(self):
        mettre_en_attente(self)
        self.assertEqual(self.client.get(self.url("transaction_retour"), {"success": "1", "state": "success"}).status_code, 200)
        self.paiement.refresh_from_db()
        self.assertEqual(self.paiement.statut, "en_attente")
        self.assertIsNone(self.paiement.paiement_confirme_le)

    def test_annulation_navigateur_ne_modifie_pas_statut(self):
        mettre_en_attente(self)
        self.assertEqual(self.client.get(self.url("transaction_annulation")).status_code, 200)
        self.paiement.refresh_from_db()
        self.assertEqual(self.paiement.statut, "en_attente")

    def test_reprise_reutilise_sans_nouvelle_tentative(self):
        self.assertEqual(self.client.post(self.url("transaction_reessayer")).status_code, 302)
        self.assertEqual(TransactionAbonnement.objects.count(), 1)

    @override_settings(PAYTECH_ENABLED=False)
    def test_paiement_desactive_refuse_lancement(self):
        with patch.object(vues, "lancer_paiement_abonnement_paytech") as lancement:
            self.assertEqual(self.client.post(self.url("transaction_lancer_paiement")).status_code, 503)
            lancement.assert_not_called()

    @override_settings(PAYTECH_PRODUCTION_CONFIRMED=False)
    def test_production_non_confirmee_refuse_preparation(self):
        self.assertEqual(self.client.post(self.url("transaction_preparer"), {"offre_code": self.offre.code}).status_code, 503)

    @override_settings(PAYTECH_ENV="test")
    def test_sandbox_non_expose_par_nouveau_parcours(self):
        self.assertEqual(self.client.get(self.url("offres")).status_code, 503)

    @override_settings(PAYTECH_TRAITEMENT_ENABLED=False)
    def test_file_non_activee_empeche_nouveau_paiement(self):
        with patch.object(vues, "lancer_paiement_abonnement_paytech") as lancement:
            self.assertEqual(self.client.post(self.url("transaction_lancer_paiement")).status_code, 503)
            lancement.assert_not_called()


@override_settings(**CONFIG)
class ProtectionFactureExistantePayTechTests(TransactionTestCase):
    def setUp(self):
        initialiser(self)
        mettre_en_attente(self)
        p = patch("httpx.Client", side_effect=AssertionError("API reelle interdite"))
        p.start()
        self.addCleanup(p.stop)

    def lancer(self):
        return lancer_paiement_abonnement_paytech(
            proprietaire_id=self.proprietaire.pk, transaction_id=self.paiement.pk,
            ipn_url="https://creditpro.example/ipn/",
            success_url="https://creditpro.example/success/",
            cancel_url="https://creditpro.example/cancel/",
        )

    def test_facture_existante_reutilisee_sans_api(self):
        paiement, existante = self.lancer()
        self.assertTrue(existante)
        self.assertEqual(paiement.pk, self.paiement.pk)

    def test_commande_payee_ailleurs_bloque_facture_en_attente(self):
        nouvelle_tentative(self, statut="payee", paiement_confirme_le=timezone.now())
        with self.assertRaises(ValidationError) as erreur:
            self.lancer()
        self.assertEqual(erreur.exception.code, "paiement_deja_confirme")

    def test_tentative_obsolete_bloquee_meme_sans_autre_facture(self):
        nouvelle_tentative(self)
        with self.assertRaises(ValidationError) as erreur:
            self.lancer()
        self.assertEqual(erreur.exception.code, "tentative_obsolete")
