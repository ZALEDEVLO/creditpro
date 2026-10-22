from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from credit.models import Abonnement, CommandeAbonnement, Proprietaire, TransactionAbonnement
from credit.views import PREUVE_CONNEXION
from credit.tests.test_commande_lancement_attribution import DonneesCommandeMixin, REGLAGES


@override_settings(**REGLAGES)
class InterfaceRepriseTests(DonneesCommandeMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.connecter_session_verifiee()

    def connecter_session_verifiee(self, utilisateur=None, client=None):
        """Fixture : session deja validee, sans simuler l'envoi du code email."""
        client = client if client is not None else self.client
        utilisateur = utilisateur if utilisateur is not None else self.proprietaire.utilisateur
        client.force_login(utilisateur)
        proprietaire = Proprietaire.objects.get(utilisateur_id=utilisateur.pk)
        self.assertIsNotNone(proprietaire.email_verifie_le)
        session = client.session
        session[PREUVE_CONNEXION] = {
            "utilisateur_id": str(proprietaire.utilisateur_id),
            "email": proprietaire.email,
            "email_verifie_le": proprietaire.email_verifie_le.isoformat(),
        }
        session.save()
        return client

    def url(self, action="detail", paiement=None):
        return reverse("proprietaire_abonnement:transaction_" + action,
                       kwargs={"pk": (paiement or self.paiement).pk})

    def incertain(self, ancien=True):
        TransactionAbonnement.objects.filter(pk=self.paiement.pk).update(
            statut="creation_en_cours", creation_resultat_incertain=True,
            a_verifier=True, motif_verification="Creation PayDunya a examiner : reseau_indisponible",
            modifie_le=timezone.now() - timedelta(seconds=900 if ancien else 0),
        )
        self.paiement.refresh_from_db()

    def echec_verifie(self):
        TransactionAbonnement.objects.filter(pk=self.paiement.pk).update(
            statut="echouee", reference_prestataire="test_" + uuid4().hex,
            statut_prestataire="failed", dernier_code_prestataire="00",
            montant_verifie=Decimal("3000"), derniere_verification_reussie_le=timezone.now(),
        )
        self.paiement.refresh_from_db()

    def test_get_n_ecrit_pas_et_n_appelle_pas_paydunya(self):
        avant = (CommandeAbonnement.objects.count(), TransactionAbonnement.objects.count())
        self.paiement.refresh_from_db()
        modifie = self.paiement.modifie_le
        response = self.client.get(self.url())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(avant, (CommandeAbonnement.objects.count(), TransactionAbonnement.objects.count()))
        self.paiement.refresh_from_db()
        self.assertEqual(modifie, self.paiement.modifie_le)
        self.http.assert_not_called()

    def test_get_reprise_refuse(self):
        self.assertEqual(self.client.get(self.url("reessayer")).status_code, 405)

    def test_post_anonyme_redirige_vers_connexion(self):
        self.client.logout()
        response = self.client.post(self.url("reessayer"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("connexion", response.url)

    def test_post_sans_csrf_refuse(self):
        client = self.connecter_session_verifiee(client=Client(enforce_csrf_checks=True))
        self.assertEqual(client.post(self.url("reessayer")).status_code, 403)

    def test_autre_proprietaire_ne_voit_pas_tentative(self):
        user = get_user_model().objects.create_user(username="autre_interface")
        Proprietaire.objects.create(
            utilisateur=user, nom="Autre", email="autre-interface@example.test",
            email_verifie_le=timezone.now(), actif=True,
        )
        self.connecter_session_verifiee(utilisateur=user)
        self.assertEqual(self.client.get(self.url()).status_code, 404)
        self.assertEqual(self.client.post(self.url("reessayer")).status_code, 404)

    def test_echec_verifie_affiche_bouton_reprise(self):
        self.echec_verifie()
        response = self.client.get(self.url())
        self.assertContains(response, "Préparer une nouvelle tentative")
        self.assertTrue(response.context["reprise_disponible"])
        self.assertFalse(response.context["reprise_risque"])

    def test_echec_verifie_post_prepare_sans_debit(self):
        self.echec_verifie()
        response = self.client.post(self.url("reessayer"))
        self.assertEqual(response.status_code, 302)
        nouvelle = TransactionAbonnement.objects.exclude(pk=self.paiement.pk).get()
        self.assertIn(str(nouvelle.pk), response.url)
        self.assertEqual(nouvelle.commande_id, self.paiement.commande_id)
        self.assertEqual(nouvelle.statut, "preparee")
        self.assertEqual(Abonnement.objects.count(), 0)
        self.http.assert_not_called()

    def test_incertain_affiche_acceptation_explicite(self):
        self.incertain()
        response = self.client.get(self.url())
        self.assertContains(response, 'name="accepter_risque"')
        self.assertContains(response, "un deuxième débit est possible")
        self.assertTrue(response.context["reprise_disponible"])

    def test_incertain_sans_acceptation_refuse(self):
        self.incertain()
        response = self.client.post(self.url("reessayer"))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(TransactionAbonnement.objects.count(), 1)

    def test_incertain_accepte_prepare_essai_distinct(self):
        self.incertain()
        response = self.client.post(self.url("reessayer"), {"accepter_risque": "oui"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(TransactionAbonnement.objects.count(), 2)
        self.paiement.refresh_from_db()
        self.assertTrue(self.paiement.creation_resultat_incertain)
        self.assertTrue(self.paiement.a_verifier)

    def test_incertain_recent_masque_reprise_et_refuse_post(self):
        self.incertain(ancien=False)
        response = self.client.get(self.url())
        self.assertFalse(response.context["reprise_disponible"])
        self.assertNotContains(response, "Préparer une nouvelle tentative")
        self.assertEqual(self.client.post(self.url("reessayer"), {"accepter_risque": "oui"}).status_code, 400)

    def test_acceptation_invalide_refusee(self):
        self.incertain()
        self.assertEqual(self.client.post(self.url("reessayer"), {"accepter_risque": "non"}).status_code, 400)
        self.assertEqual(self.client.post(self.url("reessayer"), {"accepter_risque": ["oui", "oui"]}).status_code, 400)
        self.assertEqual(TransactionAbonnement.objects.count(), 1)

    def test_post_repete_retrouve_nouvelle_tentative(self):
        self.echec_verifie()
        premiere = self.client.post(self.url("reessayer"))
        seconde = self.client.post(self.url("reessayer"))
        self.assertEqual(premiere.url, seconde.url)
        self.assertEqual(TransactionAbonnement.objects.count(), 2)

    def test_page_ancienne_propose_tentative_recente(self):
        nouvelle = self.seconde_tentative()
        response = self.client.get(self.url())
        self.assertContains(response, "Ouvrir la tentative la plus récente")
        self.assertFalse(response.context["lancement_disponible"])
        self.assertFalse(response.context["tentative_courante"])
        self.assertEqual(response.context["tentative_recente"].pk, nouvelle.pk)

    def test_ancien_lien_de_paiement_masque(self):
        self.seconde_tentative()
        token = "test_" + uuid4().hex
        lien = "https://app.paydunya.com/sandbox-checkout/invoice/" + token
        TransactionAbonnement.objects.filter(pk=self.paiement.pk).update(
            statut="en_attente", reference_prestataire=token, url_paiement=lien,
            a_verifier=False, motif_verification="", creation_resultat_incertain=False,
        )
        response = self.client.get(self.url())
        self.assertFalse(response.context["lien_paiement_disponible"])
        self.assertNotContains(response, lien)

    def test_confirmation_commande_masque_payer_et_reessayer(self):
        nouvelle = self.seconde_tentative()
        self.confirmer_pour_test(self.paiement)
        response = self.client.get(self.url(paiement=nouvelle))
        self.assertTrue(response.context["commande_payee"])
        self.assertFalse(response.context["lancement_disponible"])
        self.assertFalse(response.context["reprise_disponible"])
        self.assertEqual(self.client.post(self.url("reessayer", nouvelle), {"accepter_risque": "oui"}).status_code, 400)

    def test_historique_ne_fusionne_pas_les_tentatives(self):
        nouvelle = self.seconde_tentative()
        response = self.client.get(self.url(paiement=nouvelle))
        self.assertEqual({t.pk for t in response.context["tentatives_commande"]}, {self.paiement.pk, nouvelle.pk})
        self.assertContains(response, "Historique des tentatives")

    def test_ancienne_transaction_get_ne_cree_pas_commande(self):
        commande_id = self.paiement.commande_id
        TransactionAbonnement.objects.filter(pk=self.paiement.pk).update(commande=None)
        CommandeAbonnement.objects.filter(pk=commande_id).delete()
        response = self.client.get(self.url())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(CommandeAbonnement.objects.count(), 0)

    def test_template_live_est_selectionne_en_live(self):
        TransactionAbonnement.objects.filter(pk=self.paiement.pk).update(environnement="production")
        CommandeAbonnement.objects.filter(pk=self.paiement.commande_id).update(environnement="production")
        with override_settings(DEBUG=False, PAYDUNYA_MODE="live", PAYDUNYA_DEPLOYMENT_ENVIRONMENT="production"):
            response = self.client.get(self.url())
            self.assertEqual(response.status_code, 200)
            self.assertTemplateUsed(response, "credit/proprietaire/abonnement_transaction_live.html")
            self.assertFalse(response.context["mode_test"])

    def test_paiement_supplementaire_affiche_traitement_financier(self):
        nouvelle = self.seconde_tentative()
        self.confirmer_pour_test(self.paiement)
        self.confirmer_pour_test(nouvelle)
        self.attribuer(self.paiement)
        with self.assertRaises(ValidationError):
            self.attribuer(nouvelle)
        response = self.client.get(self.url(paiement=nouvelle))
        self.assertContains(response, "traitement financier")
        self.assertTrue(response.context["paiement_supplementaire"])
        self.assertFalse(response.context["reprise_disponible"])

    def test_session_sans_preuve_email_refusee(self):
        session = self.client.session
        session.pop(PREUVE_CONNEXION, None)
        session.save()
        self.assertEqual(self.client.get(self.url()).status_code, 403)
        self.assertEqual(self.client.post(self.url("reessayer")).status_code, 403)
        self.assertEqual(TransactionAbonnement.objects.count(), 1)

    def test_session_preuve_email_incoherente_refusee(self):
        session = self.client.session
        preuve = dict(session[PREUVE_CONNEXION])
        preuve["email"] = "incoherent@example.test"
        session[PREUVE_CONNEXION] = preuve
        session.save()
        self.assertEqual(self.client.get(self.url()).status_code, 403)
        self.assertEqual(self.client.post(self.url("reessayer")).status_code, 403)
        self.assertEqual(TransactionAbonnement.objects.count(), 1)
