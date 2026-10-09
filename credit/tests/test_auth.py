import re
from unittest.mock import patch

from django.contrib.auth import SESSION_KEY, get_user_model
from django.core import mail
from django.test import Client as ClientHTTP
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from credit.models import (
    Client,
    CodeVerificationEmail,
    Fournisseur,
    Proprietaire,
    UsageCodeEmail,
)
from credit.views import CONTEXTE_VERIFICATION, PREUVE_CONNEXION


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    DEFAULT_FROM_EMAIL="CréditPro <no-reply@example.com>",
    AUTHENTICATION_BACKENDS=[
        "django.contrib.auth.backends.ModelBackend",
    ],
)
class AuthentificationProprietairesTests(TestCase):
    """Teste la connexion avec code et les accès propriétaires."""

    mot_de_passe = "Proprietaire-Test-2026!"
    code_test = "012345"

    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        maintenant = timezone.now()

        cls.utilisateur = User.objects.create_user(
            username="proprietaire_test",
            password=cls.mot_de_passe,
        )
        cls.proprietaire = Proprietaire.objects.create(
            utilisateur=cls.utilisateur,
            nom="Propriétaire principal",
            nom_activite="Activité principale",
            email="principal@example.com",
            email_verifie_le=maintenant,
        )

        cls.autre_utilisateur = User.objects.create_user(
            username="autre_proprietaire",
            password=cls.mot_de_passe,
        )
        cls.autre_proprietaire = Proprietaire.objects.create(
            utilisateur=cls.autre_utilisateur,
            nom="Autre propriétaire",
            nom_activite="Autre activité",
            email="autre@example.com",
            email_verifie_le=maintenant,
        )

        cls.sans_profil = User.objects.create_user(
            username="sans_profil",
            password=cls.mot_de_passe,
        )

        cls.administrateur = User.objects.create_superuser(
            username="admin_test",
            email="admin@example.com",
            password=cls.mot_de_passe,
        )

        Client.objects.create(
            proprietaire=cls.proprietaire,
            nom="Client principal",
            telephone="771000001",
        )
        Fournisseur.objects.create(
            proprietaire=cls.proprietaire,
            nom="Fournisseur principal 1",
            telephone="771000002",
        )
        Fournisseur.objects.create(
            proprietaire=cls.proprietaire,
            nom="Fournisseur principal 2",
            telephone="771000003",
        )

        Client.objects.create(
            proprietaire=cls.autre_proprietaire,
            nom="Autre client 1",
            telephone="772000001",
        )
        Client.objects.create(
            proprietaire=cls.autre_proprietaire,
            nom="Autre client 2",
            telephone="772000002",
        )
        Fournisseur.objects.create(
            proprietaire=cls.autre_proprietaire,
            nom="Autre fournisseur",
            telephone="772000003",
        )

    def url_connexion(self):
        return reverse("credit:connexion")

    def url_verification(self):
        return reverse("credit:verification_email")

    def url_tableau_de_bord(self):
        return reverse("credit:tableau_de_bord")

    def url_deconnexion(self):
        return reverse("credit:deconnexion")

    def connecter(self, utilisateur=None, **modifications):
        """Exécute uniquement l'étape mot de passe."""

        if utilisateur is None:
            utilisateur = self.utilisateur

        donnees = {
            "username": utilisateur.username,
            "password": self.mot_de_passe,
        }
        donnees.update(modifications)

        with patch(
            "credit.email_services.secrets.randbelow",
            return_value=12345,
        ):
            return self.client.post(
                self.url_connexion(),
                data=donnees,
            )

    def valider_code(self, code=None, **modifications):
        donnees = {
            "code": self.code_test if code is None else code,
        }
        donnees.update(modifications)

        return self.client.post(
            self.url_verification(),
            data=donnees,
        )

    def ouvrir_session_verifiee(self, proprietaire=None, client=None):
        """Simule une session vérifiée pour les tests d'accès."""

        if proprietaire is None:
            proprietaire = self.proprietaire

        if client is None:
            client = self.client

        proprietaire.refresh_from_db()
        client.force_login(proprietaire.utilisateur)

        session = client.session
        session[PREUVE_CONNEXION] = {
            "utilisateur_id": str(proprietaire.utilisateur_id),
            "email": proprietaire.email,
            "email_verifie_le": (
                proprietaire.email_verifie_le.isoformat()
            ),
        }
        session.save()

    def verifier_connexion_refusee(self, utilisateur):
        reponse = self.connecter(utilisateur)

        self.assertEqual(reponse.status_code, 200)
        self.assertTemplateUsed(reponse, "credit/connexion.html")
        self.assertTrue(
            reponse.context["form"].non_field_errors()
        )
        self.assertNotIn(SESSION_KEY, self.client.session)
        self.assertNotIn(
            CONTEXTE_VERIFICATION,
            self.client.session,
        )
        self.assertEqual(len(mail.outbox), 0)

    # --------------------------------------------------
    # Connexion en deux étapes
    # --------------------------------------------------
    def test_page_connexion_accessible(self):
        reponse = self.client.get(self.url_connexion())

        self.assertEqual(reponse.status_code, 200)
        self.assertTemplateUsed(reponse, "credit/connexion.html")
        self.assertContains(reponse, 'name="username"')
        self.assertContains(reponse, 'name="password"')
        self.assertContains(
            reponse,
            reverse("credit:inscription"),
        )
        self.assertNotContains(reponse, "Accès administratif")

    def test_identifiants_valides_preparent_code_sans_connexion(self):
        reponse = self.connecter()

        self.assertRedirects(reponse, self.url_verification())
        self.assertNotIn(SESSION_KEY, self.client.session)
        self.assertNotIn(PREUVE_CONNEXION, self.client.session)
        self.assertEqual(len(mail.outbox), 1)

        contexte = self.client.session[CONTEXTE_VERIFICATION]
        demande = CodeVerificationEmail.objects.get()

        self.assertEqual(
            contexte["proprietaire_id"],
            self.proprietaire.pk,
        )
        self.assertEqual(
            contexte["demande_id"],
            str(demande.pk),
        )
        self.assertEqual(contexte["usage"], UsageCodeEmail.CONNEXION)
        self.assertEqual(demande.usage, UsageCodeEmail.CONNEXION)

    def test_code_valide_ouvre_tableau_de_bord(self):
        self.connecter()
        reponse = self.valider_code()

        self.assertRedirects(reponse, self.url_tableau_de_bord())
        self.assertEqual(
            self.client.session[SESSION_KEY],
            str(self.utilisateur.pk),
        )
        self.assertIn(PREUVE_CONNEXION, self.client.session)
        self.assertNotIn(
            CONTEXTE_VERIFICATION,
            self.client.session,
        )

        demande = CodeVerificationEmail.objects.get()
        self.assertIsNotNone(demande.utilise_le)

    def test_mauvais_mot_de_passe_refuse(self):
        reponse = self.connecter(password="Mot-de-passe-incorrect")

        self.assertEqual(reponse.status_code, 200)
        self.assertTrue(
            reponse.context["form"].non_field_errors()
        )
        self.assertNotIn(SESSION_KEY, self.client.session)
        self.assertEqual(CodeVerificationEmail.objects.count(), 0)

    def test_mauvais_code_refuse_et_compte_echec(self):
        self.connecter()
        reponse = self.valider_code("999999")

        self.assertEqual(reponse.status_code, 200)
        self.assertTrue(
            reponse.context["form"].non_field_errors()
        )
        self.assertNotIn(SESSION_KEY, self.client.session)

        demande = CodeVerificationEmail.objects.get()
        self.proprietaire.refresh_from_db()

        self.assertEqual(demande.tentatives, 1)
        self.assertEqual(
            self.proprietaire.codes_echecs_fenetre,
            1,
        )

    def test_code_mal_forme_parvient_au_service(self):
        self.connecter()
        reponse = self.valider_code("01234x")

        self.assertEqual(reponse.status_code, 200)
        self.assertNotIn(SESSION_KEY, self.client.session)

        demande = CodeVerificationEmail.objects.get()
        self.assertEqual(demande.tentatives, 1)

    def test_verification_sans_contexte_redirige(self):
        reponse = self.client.get(self.url_verification())

        self.assertRedirects(reponse, self.url_connexion())
        self.assertEqual(len(mail.outbox), 0)

    def test_contexte_expire_refuse(self):
        self.connecter()

        session = self.client.session
        contexte = session[CONTEXTE_VERIFICATION]
        contexte["cree_timestamp"] -= 901
        session[CONTEXTE_VERIFICATION] = contexte
        session.save()

        reponse = self.valider_code()

        self.assertRedirects(reponse, self.url_connexion())
        self.assertNotIn(SESSION_KEY, self.client.session)
        self.assertNotIn(
            CONTEXTE_VERIFICATION,
            self.client.session,
        )

    def test_changement_mot_de_passe_invalide_contexte(self):
        self.connecter()

        utilisateur = get_user_model().objects.get(
            pk=self.utilisateur.pk,
        )
        utilisateur.set_password("Nouveau-MotDePasse-2026!")
        utilisateur.save(update_fields=["password"])

        reponse = self.valider_code()

        self.assertRedirects(reponse, self.url_connexion())
        self.assertNotIn(SESSION_KEY, self.client.session)

    def test_connexion_compte_desactive_refusee(self):
        get_user_model().objects.filter(
            pk=self.utilisateur.pk,
        ).update(is_active=False)

        self.verifier_connexion_refusee(self.utilisateur)

    def test_connexion_espace_suspendu_refusee(self):
        Proprietaire.objects.filter(
            pk=self.proprietaire.pk,
        ).update(actif=False)

        self.verifier_connexion_refusee(self.utilisateur)

    def test_connexion_sans_profil_refusee(self):
        self.verifier_connexion_refusee(self.sans_profil)

    def test_connexion_administrateur_refusee(self):
        self.verifier_connexion_refusee(self.administrateur)

    def test_connexion_sans_email_refusee(self):
        Proprietaire.objects.filter(
            pk=self.proprietaire.pk,
        ).update(email=None, email_verifie_le=None)

        self.verifier_connexion_refusee(self.utilisateur)

    def test_email_non_verifie_utilise_parcours_inscription(self):
        Proprietaire.objects.filter(
            pk=self.proprietaire.pk,
        ).update(email_verifie_le=None)

        reponse = self.connecter()

        self.assertRedirects(reponse, self.url_verification())
        self.assertNotIn(SESSION_KEY, self.client.session)
        self.assertEqual(
            self.client.session[CONTEXTE_VERIFICATION]["usage"],
            UsageCodeEmail.INSCRIPTION,
        )

        reponse = self.valider_code()
        self.assertRedirects(reponse, self.url_tableau_de_bord())

        self.proprietaire.refresh_from_db()
        self.assertTrue(self.proprietaire.email_est_verifie)

    def test_destination_externe_ignoree(self):
        reponse = self.connecter(next="https://example.com/")

        self.assertRedirects(reponse, self.url_verification())

        reponse = self.valider_code(next="https://example.com/")
        self.assertRedirects(reponse, self.url_tableau_de_bord())

    # --------------------------------------------------
    # Protection des données
    # --------------------------------------------------
    def test_anonyme_redirige_vers_connexion(self):
        reponse = self.client.get(self.url_tableau_de_bord())

        destination = (
            f"{self.url_connexion()}"
            f"?next={self.url_tableau_de_bord()}"
        )
        self.assertRedirects(reponse, destination)

    def test_mot_de_passe_seul_ne_donne_pas_acces(self):
        self.connecter()

        reponse = self.client.get(self.url_tableau_de_bord())

        self.assertEqual(reponse.status_code, 302)
        self.assertNotIn(SESSION_KEY, self.client.session)

    def test_session_sans_preuve_refusee(self):
        self.client.force_login(self.utilisateur)

        reponse = self.client.get(self.url_tableau_de_bord())

        self.assertEqual(reponse.status_code, 403)

    def test_pages_clients_sans_preuve_refusees(self):
        self.client.force_login(self.utilisateur)

        reponse = self.client.get(reverse("credit:client_liste"))

        self.assertEqual(reponse.status_code, 403)

    def test_tableau_de_bord_limite_au_proprietaire_connecte(self):
        cas = (
            (
                self.proprietaire,
                1,
                2,
                self.autre_proprietaire.nom,
            ),
            (
                self.autre_proprietaire,
                2,
                1,
                self.proprietaire.nom,
            ),
        )

        for profil, clients, fournisseurs, nom_etranger in cas:
            with self.subTest(proprietaire=profil.pk):
                self.ouvrir_session_verifiee(profil)

                reponse = self.client.get(self.url_tableau_de_bord())

                self.assertEqual(reponse.status_code, 200)
                self.assertTemplateUsed(
                    reponse,
                    "credit/tableau_de_bord.html",
                )
                self.assertEqual(
                    reponse.context["proprietaire"].pk,
                    profil.pk,
                )
                self.assertEqual(
                    reponse.context["nombre_clients"],
                    clients,
                )
                self.assertEqual(
                    reponse.context["nombre_fournisseurs"],
                    fournisseurs,
                )
                self.assertContains(reponse, profil.nom)
                self.assertNotContains(reponse, nom_etranger)

                self.client.logout()

    def test_suspension_bloque_session_deja_ouverte(self):
        self.connecter()
        self.valider_code()
        self.assertIn(SESSION_KEY, self.client.session)

        Proprietaire.objects.filter(
            pk=self.proprietaire.pk,
        ).update(actif=False)

        reponse = self.client.get(self.url_tableau_de_bord())

        self.assertEqual(reponse.status_code, 403)
        self.assertNotContains(
            reponse,
            self.proprietaire.nom,
            status_code=403,
        )

    def test_suspension_entre_mot_de_passe_et_code_refusee(self):
        self.connecter()

        Proprietaire.objects.filter(
            pk=self.proprietaire.pk,
        ).update(actif=False)

        reponse = self.valider_code()

        self.assertEqual(reponse.status_code, 403)
        self.assertNotIn(SESSION_KEY, self.client.session)

        demande = CodeVerificationEmail.objects.get()
        self.assertIsNone(demande.utilise_le)

    def test_changement_email_bloque_session_verifiee(self):
        self.ouvrir_session_verifiee()

        Proprietaire.objects.filter(
            pk=self.proprietaire.pk,
        ).update(email="nouvelle@example.com")

        reponse = self.client.get(self.url_tableau_de_bord())

        self.assertEqual(reponse.status_code, 403)

    def test_tableau_de_bord_sans_profil_refuse(self):
        self.client.force_login(self.sans_profil)

        reponse = self.client.get(self.url_tableau_de_bord())

        self.assertEqual(reponse.status_code, 403)

    def test_tableau_de_bord_administrateur_refuse(self):
        self.client.force_login(self.administrateur)

        reponse = self.client.get(self.url_tableau_de_bord())

        self.assertEqual(reponse.status_code, 403)

    def test_tableau_de_bord_refuse_post(self):
        self.ouvrir_session_verifiee()

        reponse = self.client.post(self.url_tableau_de_bord())

        self.assertEqual(reponse.status_code, 405)

    # --------------------------------------------------
    # Déconnexion et CSRF
    # --------------------------------------------------
    def test_deconnexion_get_refusee_et_session_conservee(self):
        self.ouvrir_session_verifiee()

        reponse = self.client.get(self.url_deconnexion())

        self.assertEqual(reponse.status_code, 405)
        self.assertIn(SESSION_KEY, self.client.session)

    def test_deconnexion_post_ferme_session(self):
        self.ouvrir_session_verifiee()

        reponse = self.client.post(self.url_deconnexion())

        self.assertRedirects(reponse, self.url_connexion())
        self.assertNotIn(SESSION_KEY, self.client.session)
        self.assertNotIn(PREUVE_CONNEXION, self.client.session)

        reponse = self.client.get(self.url_tableau_de_bord())
        self.assertEqual(reponse.status_code, 302)

    def test_deconnexion_exige_jeton_csrf(self):
        client_csrf = ClientHTTP(enforce_csrf_checks=True)
        self.ouvrir_session_verifiee(client=client_csrf)

        reponse = client_csrf.get(self.url_tableau_de_bord())
        self.assertEqual(reponse.status_code, 200)

        reponse = client_csrf.post(self.url_deconnexion())
        self.assertEqual(reponse.status_code, 403)
        self.assertIn(SESSION_KEY, client_csrf.session)

        reponse = client_csrf.get(self.url_tableau_de_bord())
        resultat = re.search(
            r'name="csrfmiddlewaretoken" value="([^"]+)"',
            reponse.content.decode(),
        )
        self.assertIsNotNone(resultat)

        reponse = client_csrf.post(
            self.url_deconnexion(),
            data={"csrfmiddlewaretoken": resultat.group(1)},
        )

        self.assertRedirects(reponse, self.url_connexion())
        self.assertNotIn(SESSION_KEY, client_csrf.session)