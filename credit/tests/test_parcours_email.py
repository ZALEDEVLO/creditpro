from datetime import timedelta
import re
from smtplib import SMTPException
from unittest.mock import patch

from django.contrib.auth import SESSION_KEY, get_user_model
from django.core import mail
from django.test import Client as ClientHTTP
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils.html import escape

from credit.abonnement_acces_services import ecriture_metier_autorisee
from credit.models import (
    Abonnement,
    CodeVerificationEmail,
    Proprietaire,
    TypeOffreAbonnement,
    UsageCodeEmail,
)
from credit.tests.abonnement_fixtures import preparer_configuration_essai
from credit.views import CONTEXTE_VERIFICATION, PREUVE_CONNEXION


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    DEFAULT_FROM_EMAIL="CréditPro <no-reply@example.com>",
    AUTHENTICATION_BACKENDS=["django.contrib.auth.backends.ModelBackend"],
)
class ParcoursEmailTests(TestCase):
    """Teste inscription, vérification, renvoi et essai automatique."""

    mot_de_passe = "CreditPro!2026-K8vR"
    code_initial = "012345"
    code_renvoye = "654321"

    @classmethod
    def setUpTestData(cls):
        cls.parametres, cls.offre_essai = preparer_configuration_essai()

    def url_inscription(self):
        return reverse("credit:inscription")

    def url_verification(self):
        return reverse("credit:verification_email")

    def url_renvoi(self):
        return reverse("credit:renvoyer_code_email")

    def donnees_inscription(self, **modifications):
        donnees = {
            "username": "nouveau_proprietaire",
            "email": "moussa@example.com",
            "nom": "Moussa Fall",
            "telephone": "772345678",
            "nom_activite": "Activité Moussa",
            "adresse": "Thiès",
            "password1": self.mot_de_passe,
            "password2": self.mot_de_passe,
        }
        donnees.update(modifications)
        return donnees

    def inscrire(self, client=None, **modifications):
        client = self.client if client is None else client
        with patch("credit.email_services.secrets.randbelow", return_value=12345):
            return client.post(
                self.url_inscription(),
                data=self.donnees_inscription(**modifications),
            )

    def valider(self, code=None, **modifications):
        donnees = {"code": self.code_initial if code is None else code}
        donnees.update(modifications)
        return self.client.post(self.url_verification(), data=donnees)

    def renvoyer_apres_delai(self, client=None, **modifications):
        client = self.client if client is None else client
        derniere = CodeVerificationEmail.objects.order_by("-cree_le").first()
        moment = derniere.cree_le + timedelta(seconds=61)
        with patch("credit.email_services.timezone.now", return_value=moment):
            with patch("credit.email_services.secrets.randbelow", return_value=654321):
                return client.post(self.url_renvoi(), data=modifications)

    def jeton_csrf(self, reponse):
        resultat = re.search(
            r'name="csrfmiddlewaretoken" value="([^"]+)"',
            reponse.content.decode(),
        )
        self.assertIsNotNone(resultat)
        return resultat.group(1)

    # Inscription depuis la page
    def test_page_inscription_accessible(self):
        reponse = self.client.get(self.url_inscription())
        self.assertEqual(reponse.status_code, 200)
        self.assertTemplateUsed(reponse, "credit/inscription.html")
        self.assertContains(reponse, 'name="email"')
        self.assertContains(reponse, 'name="password1"')
        self.assertEqual(get_user_model().objects.count(), 0)

    def test_inscription_prepare_code_sans_connexion(self):
        reponse = self.inscrire()
        self.assertRedirects(reponse, self.url_verification())
        self.assertEqual(get_user_model().objects.count(), 1)
        self.assertEqual(Proprietaire.objects.count(), 1)
        self.assertEqual(len(mail.outbox), 1)
        self.assertNotIn(SESSION_KEY, self.client.session)
        self.assertNotIn(PREUVE_CONNEXION, self.client.session)
        proprietaire = Proprietaire.objects.get()
        demande = CodeVerificationEmail.objects.get()
        contexte = self.client.session[CONTEXTE_VERIFICATION]
        self.assertFalse(proprietaire.email_est_verifie)
        self.assertEqual(demande.usage, UsageCodeEmail.INSCRIPTION)
        self.assertEqual(contexte["proprietaire_id"], proprietaire.pk)
        self.assertEqual(contexte["demande_id"], str(demande.pk))
        self.assertEqual(mail.outbox[0].to, ["moussa@example.com"])
        self.assertEqual(Abonnement.objects.count(), 0)

    def test_validation_termine_inscription_et_connecte(self):
        self.inscrire()
        reponse = self.valider()
        self.assertRedirects(reponse, reverse("credit:tableau_de_bord"))
        proprietaire = Proprietaire.objects.get()
        demande = CodeVerificationEmail.objects.get()
        self.assertTrue(proprietaire.email_est_verifie)
        self.assertIsNotNone(demande.utilise_le)
        self.assertEqual(
            self.client.session[SESSION_KEY], str(proprietaire.utilisateur_id),
        )
        self.assertIn(PREUVE_CONNEXION, self.client.session)
        self.assertNotIn(CONTEXTE_VERIFICATION, self.client.session)
        essai = Abonnement.objects.get(proprietaire=proprietaire)
        self.assertEqual(essai.type_offre_applique, TypeOffreAbonnement.ESSAI)
        self.assertEqual(essai.debut_le, proprietaire.cree_le)
        self.assertEqual(essai.echeance_le, proprietaire.cree_le + timedelta(days=30))
        self.assertTrue(ecriture_metier_autorisee(proprietaire))

    def test_inscription_invalide_ne_cree_rien(self):
        reponse = self.inscrire(email="email-invalide")
        self.assertEqual(reponse.status_code, 200)
        self.assertIn("email", reponse.context["form"].errors)
        self.assertEqual(get_user_model().objects.count(), 0)
        self.assertEqual(Proprietaire.objects.count(), 0)
        self.assertEqual(CodeVerificationEmail.objects.count(), 0)
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(Abonnement.objects.count(), 0)

    def test_doublon_inscription_ne_cree_pas_second_compte(self):
        self.inscrire()
        reponse = self.inscrire()
        self.assertEqual(reponse.status_code, 200)
        self.assertTrue(reponse.context["form"].errors)
        self.assertEqual(get_user_model().objects.count(), 1)
        self.assertEqual(Proprietaire.objects.count(), 1)
        self.assertEqual(len(mail.outbox), 1)

    def test_privileges_postes_ignores(self):
        reponse = self.inscrire(
            is_staff="on", is_superuser="on",
            email_verifie_le="2026-10-07", actif="",
        )
        self.assertRedirects(reponse, self.url_verification())
        proprietaire = Proprietaire.objects.get()
        utilisateur = proprietaire.utilisateur
        self.assertFalse(utilisateur.is_staff)
        self.assertFalse(utilisateur.is_superuser)
        self.assertTrue(utilisateur.is_active)
        self.assertTrue(proprietaire.actif)
        self.assertFalse(proprietaire.email_est_verifie)

    # Échec email et reprise
    def test_echec_smtp_conserve_compte_et_affiche_erreur(self):
        with patch("credit.email_services.send_mail",
                   side_effect=SMTPException("Erreur simulée")):
            reponse = self.inscrire()
        self.assertRedirects(reponse, self.url_verification())
        self.assertEqual(get_user_model().objects.count(), 1)
        self.assertEqual(Proprietaire.objects.count(), 1)
        self.assertNotIn(SESSION_KEY, self.client.session)
        contexte = self.client.session[CONTEXTE_VERIFICATION]
        self.assertIsNone(contexte["demande_id"])
        self.assertTrue(contexte["erreur_envoi"])
        demande = CodeVerificationEmail.objects.get()
        self.assertIsNone(demande.envoye_le)
        self.assertIsNotNone(demande.invalide_le)
        reponse = self.client.get(self.url_verification())
        self.assertContains(reponse, escape("L'envoi du code a échoué"))

    def test_renvoi_apres_echec_smtp_permet_validation(self):
        with patch("credit.email_services.send_mail",
                   side_effect=SMTPException("Erreur simulée")):
            self.inscrire()
        reponse = self.renvoyer_apres_delai()
        self.assertRedirects(reponse, self.url_verification())
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(
            self.client.session[CONTEXTE_VERIFICATION]["erreur_envoi"], "",
        )
        reponse = self.valider(self.code_renvoye)
        self.assertRedirects(reponse, reverse("credit:tableau_de_bord"))
        self.assertTrue(Proprietaire.objects.get().email_est_verifie)
        self.assertEqual(Abonnement.objects.count(), 1)

    def test_validation_sans_code_envoye_refusee(self):
        with patch("credit.email_services.send_mail", return_value=0):
            self.inscrire()
        reponse = self.valider()
        self.assertEqual(reponse.status_code, 200)
        self.assertTrue(reponse.context["form"].non_field_errors())
        self.assertNotIn(SESSION_KEY, self.client.session)
        self.assertFalse(Proprietaire.objects.get().email_est_verifie)
        self.assertEqual(Abonnement.objects.count(), 0)

    # Renvoi
    def test_renvoi_get_refuse(self):
        self.inscrire()
        reponse = self.client.get(self.url_renvoi())
        self.assertEqual(reponse.status_code, 405)
        self.assertEqual(len(mail.outbox), 1)

    def test_renvoi_sans_contexte_redirige(self):
        reponse = self.client.post(self.url_renvoi())
        self.assertRedirects(reponse, reverse("credit:connexion"))
        self.assertEqual(CodeVerificationEmail.objects.count(), 0)

    def test_renvoi_trop_rapide_conserve_demande(self):
        self.inscrire()
        ancienne = CodeVerificationEmail.objects.get()
        moment = ancienne.cree_le + timedelta(seconds=10)
        with patch("credit.email_services.timezone.now", return_value=moment):
            reponse = self.client.post(self.url_renvoi())
        self.assertRedirects(reponse, self.url_verification())
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(CodeVerificationEmail.objects.count(), 1)
        self.assertEqual(
            self.client.session[CONTEXTE_VERIFICATION]["demande_id"],
            str(ancienne.pk),
        )
        ancienne.refresh_from_db()
        self.assertIsNone(ancienne.invalide_le)
        reponse = self.client.get(self.url_verification())
        self.assertContains(reponse, "Attendez 60 secondes")

    def test_renvoi_autorise_remplace_demande_en_session(self):
        self.inscrire()
        ancienne = CodeVerificationEmail.objects.get()
        reponse = self.renvoyer_apres_delai()
        self.assertRedirects(reponse, self.url_verification())
        self.assertEqual(len(mail.outbox), 2)
        self.assertEqual(CodeVerificationEmail.objects.count(), 2)
        ancienne.refresh_from_db()
        self.assertIsNotNone(ancienne.invalide_le)
        contexte = self.client.session[CONTEXTE_VERIFICATION]
        self.assertNotEqual(contexte["demande_id"], str(ancienne.pk))
        nouvelle = CodeVerificationEmail.objects.get(pk=contexte["demande_id"])
        self.assertIsNone(nouvelle.invalide_le)
        self.assertIn(self.code_renvoye, mail.outbox[-1].body)

    def test_ancien_code_refuse_apres_renvoi(self):
        self.inscrire()
        self.renvoyer_apres_delai()
        reponse = self.valider(self.code_initial)
        self.assertEqual(reponse.status_code, 200)
        self.assertNotIn(SESSION_KEY, self.client.session)
        reponse = self.valider(self.code_renvoye)
        self.assertRedirects(reponse, reverse("credit:tableau_de_bord"))

    def test_visite_verification_ne_renvoie_pas_email(self):
        self.inscrire()
        for _ in range(3):
            reponse = self.client.get(self.url_verification())
            self.assertEqual(reponse.status_code, 200)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(CodeVerificationEmail.objects.count(), 1)
        self.assertEqual(Abonnement.objects.count(), 0)

    # Identifiants imposés par la session
    def test_identifiants_postes_ignores_a_la_validation(self):
        self.inscrire()
        proprietaire = Proprietaire.objects.get()
        reponse = self.valider(
            proprietaire_id=999999, demande_id="identifiant-invalide",
            usage=UsageCodeEmail.CONNEXION, utilisateur_id=999999,
        )
        self.assertRedirects(reponse, reverse("credit:tableau_de_bord"))
        self.assertEqual(
            self.client.session[SESSION_KEY], str(proprietaire.utilisateur_id),
        )

    def test_identifiants_postes_ignores_au_renvoi(self):
        self.inscrire()
        proprietaire = Proprietaire.objects.get()
        reponse = self.renvoyer_apres_delai(
            proprietaire_id=999999, usage=UsageCodeEmail.CONNEXION,
        )
        self.assertRedirects(reponse, self.url_verification())
        contexte = self.client.session[CONTEXTE_VERIFICATION]
        demande = CodeVerificationEmail.objects.get(pk=contexte["demande_id"])
        self.assertEqual(demande.proprietaire_id, proprietaire.pk)
        self.assertEqual(demande.usage, UsageCodeEmail.INSCRIPTION)
        self.assertEqual(mail.outbox[-1].to, [proprietaire.email])

    # CSRF : refus sans jeton, réussite avec jeton
    def test_inscription_exige_csrf(self):
        client_csrf = ClientHTTP(enforce_csrf_checks=True)
        reponse = client_csrf.post(
            self.url_inscription(), data=self.donnees_inscription(),
        )
        self.assertEqual(reponse.status_code, 403)
        self.assertEqual(get_user_model().objects.count(), 0)
        page = client_csrf.get(self.url_inscription())
        reponse = self.inscrire(
            client=client_csrf, csrfmiddlewaretoken=self.jeton_csrf(page),
        )
        self.assertRedirects(reponse, self.url_verification())
        self.assertEqual(Proprietaire.objects.count(), 1)

    def test_verification_exige_csrf(self):
        client_csrf = ClientHTTP(enforce_csrf_checks=True)
        page = client_csrf.get(self.url_inscription())
        self.inscrire(
            client=client_csrf, csrfmiddlewaretoken=self.jeton_csrf(page),
        )
        reponse = client_csrf.post(
            self.url_verification(), data={"code": self.code_initial},
        )
        self.assertEqual(reponse.status_code, 403)
        self.assertNotIn(SESSION_KEY, client_csrf.session)
        self.assertEqual(CodeVerificationEmail.objects.get().tentatives, 0)
        page = client_csrf.get(self.url_verification())
        reponse = client_csrf.post(
            self.url_verification(),
            data={
                "code": self.code_initial,
                "csrfmiddlewaretoken": self.jeton_csrf(page),
            },
        )
        self.assertRedirects(reponse, reverse("credit:tableau_de_bord"))
        self.assertIn(SESSION_KEY, client_csrf.session)
        self.assertEqual(Abonnement.objects.count(), 1)

    def test_renvoi_exige_csrf(self):
        client_csrf = ClientHTTP(enforce_csrf_checks=True)
        page = client_csrf.get(self.url_inscription())
        self.inscrire(
            client=client_csrf, csrfmiddlewaretoken=self.jeton_csrf(page),
        )
        reponse = client_csrf.post(self.url_renvoi())
        self.assertEqual(reponse.status_code, 403)
        self.assertEqual(len(mail.outbox), 1)
        page = client_csrf.get(self.url_verification())
        reponse = self.renvoyer_apres_delai(
            client=client_csrf, csrfmiddlewaretoken=self.jeton_csrf(page),
        )
        self.assertRedirects(reponse, self.url_verification())
        self.assertEqual(len(mail.outbox), 2)

    # Nouveaux tests du parcours avec abonnement
    def test_essai_automatique_visible_dans_abonnement(self):
        self.inscrire()
        reponse = self.valider()
        self.assertRedirects(reponse, reverse("credit:tableau_de_bord"))
        proprietaire = Proprietaire.objects.get()
        reponse = self.client.get(reverse("proprietaire_abonnement:detail"))
        self.assertEqual(reponse.status_code, 200)
        self.assertEqual(reponse.context["periode_selectionnee"]["etat"], "essai")
        self.assertContains(reponse, "Essai gratuit")
        self.assertTrue(ecriture_metier_autorisee(proprietaire))
        self.assertEqual(Abonnement.objects.count(), 1)

    def test_configuration_manquante_ne_connecte_pas_et_code_reutilisable(self):
        self.parametres.delete()
        self.inscrire()
        with self.assertLogs("credit.email_services", level="WARNING"):
            reponse = self.valider()
        self.assertEqual(reponse.status_code, 200)
        self.assertTrue(reponse.context["form"].non_field_errors())
        self.assertNotIn(SESSION_KEY, self.client.session)
        self.assertNotIn(PREUVE_CONNEXION, self.client.session)
        self.assertIn(CONTEXTE_VERIFICATION, self.client.session)
        proprietaire = Proprietaire.objects.get()
        demande = CodeVerificationEmail.objects.get()
        self.assertFalse(proprietaire.email_est_verifie)
        self.assertIsNone(demande.utilise_le)
        self.assertIsNone(demande.invalide_le)
        self.assertEqual(demande.tentatives, 0)
        self.assertEqual(Abonnement.objects.count(), 0)
        preparer_configuration_essai()
        reponse = self.valider()
        self.assertRedirects(reponse, reverse("credit:tableau_de_bord"))
        self.assertIn(SESSION_KEY, self.client.session)
        self.assertEqual(Abonnement.objects.count(), 1)

    def test_visites_abonnement_ne_prolongent_pas_essai(self):
        self.inscrire()
        self.valider()
        avant = list(Abonnement.objects.values())
        for _ in range(3):
            reponse = self.client.get(reverse("proprietaire_abonnement:detail"))
            self.assertEqual(reponse.status_code, 200)
        self.assertEqual(list(Abonnement.objects.values()), avant)

    def test_verification_tardive_http_conserve_date_inscription(self):
        self.inscrire()
        proprietaire = Proprietaire.objects.get()
        inscription = proprietaire.cree_le - timedelta(days=5)
        Proprietaire.objects.filter(pk=proprietaire.pk).update(cree_le=inscription)
        reponse = self.valider()
        self.assertRedirects(reponse, reverse("credit:tableau_de_bord"))
        essai = Abonnement.objects.get(proprietaire=proprietaire)
        self.assertEqual(essai.debut_le, inscription)
        self.assertEqual(essai.echeance_le, inscription + timedelta(days=30))
        self.assertTrue(ecriture_metier_autorisee(proprietaire))
