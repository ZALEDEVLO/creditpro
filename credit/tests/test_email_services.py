from datetime import timedelta
from decimal import Decimal
from smtplib import SMTPException
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password
from django.core import mail
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase, override_settings
from django.utils import timezone

from credit.abonnement_acces_services import ecriture_metier_autorisee
from credit.abonnement_services import attribuer_essai_gratuit
from credit.email_services import envoyer_code_email, verifier_code_email
from credit.models import (
    Abonnement,
    CodeVerificationEmail,
    OffreAbonnement,
    Proprietaire,
    TypeOffreAbonnement,
    UsageCodeEmail,
)
from credit.tests.abonnement_fixtures import preparer_configuration_essai


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    DEFAULT_FROM_EMAIL="CréditPro <no-reply@example.com>",
)
class ServicesVerificationEmailTests(TestCase):
    """Teste les codes email et l'essai automatique sans email réel."""

    code_test = "012345"

    @classmethod
    def setUpTestData(cls):
        cls.parametres, cls.offre_essai = preparer_configuration_essai()
        User = get_user_model()
        cls.utilisateur = User.objects.create_user(
            username="email_service_principal",
            password="Email-Service-Test-2026!",
        )
        cls.proprietaire = Proprietaire.objects.create(
            utilisateur=cls.utilisateur,
            nom="Propriétaire principal",
            email="awa@example.com",
        )
        autre_utilisateur = User.objects.create_user(
            username="email_service_autre",
            password="Autre-Service-Test-2026!",
        )
        cls.autre_proprietaire = Proprietaire.objects.create(
            utilisateur=autre_utilisateur,
            nom="Autre propriétaire",
            email="moussa@example.com",
        )

    def setUp(self):
        self.instant = timezone.now()

    def marquer_email_verifie(self):
        Proprietaire.objects.filter(pk=self.proprietaire.pk).update(
            email_verifie_le=self.instant,
        )
        self.proprietaire.refresh_from_db()

    def envoyer(self, usage=UsageCodeEmail.INSCRIPTION,
                moment=None, proprietaire=None):
        moment = self.instant if moment is None else moment
        proprietaire = self.proprietaire if proprietaire is None else proprietaire
        with patch("credit.email_services.timezone.now", return_value=moment):
            with patch("credit.email_services.secrets.randbelow", return_value=12345):
                return envoyer_code_email(
                    proprietaire_id=proprietaire.pk,
                    usage=usage,
                )

    def verifier(self, demande, code=None, moment=None,
                 proprietaire=None, usage=None):
        moment = self.instant if moment is None else moment
        proprietaire = self.proprietaire if proprietaire is None else proprietaire
        usage = demande.usage if usage is None else usage
        code = self.code_test if code is None else code
        with patch("credit.email_services.timezone.now", return_value=moment):
            return verifier_code_email(
                proprietaire_id=proprietaire.pk,
                demande_id=demande.pk,
                usage=usage,
                code=code,
            )

    def verifier_activation_annulee(self, demande):
        demande.refresh_from_db()
        self.proprietaire.refresh_from_db()
        self.assertIsNone(demande.utilise_le)
        self.assertIsNone(demande.invalide_le)
        self.assertEqual(demande.tentatives, 0)
        self.assertIsNone(self.proprietaire.email_verifie_le)
        self.assertEqual(self.proprietaire.codes_echecs_fenetre, 0)
        self.assertEqual(self.proprietaire.codes_envois_fenetre, 1)
        self.assertEqual(Abonnement.objects.count(), 0)

    # Envoi et usages
    def test_envoi_inscription_et_empreinte(self):
        demande = self.envoyer()
        demande.refresh_from_db()
        self.proprietaire.refresh_from_db()
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["awa@example.com"])
        self.assertIn(self.code_test, mail.outbox[0].body)
        self.assertEqual(demande.usage, UsageCodeEmail.INSCRIPTION)
        self.assertEqual(demande.envoye_le, self.instant)
        self.assertEqual(demande.expire_le, self.instant + timedelta(minutes=5))
        self.assertNotEqual(demande.code_hache, self.code_test)
        self.assertTrue(check_password(
            f"{demande.pk}:{self.code_test}", demande.code_hache,
        ))
        self.assertTrue(demande.est_utilisable)
        self.assertEqual(self.proprietaire.codes_envois_fenetre, 1)
        self.assertEqual(self.proprietaire.code_dernier_envoi_le, self.instant)
        self.assertEqual(Abonnement.objects.count(), 0)

    def test_connexion_email_non_verifie_refusee(self):
        with self.assertRaises(ValidationError) as erreur:
            self.envoyer(usage=UsageCodeEmail.CONNEXION)
        self.assertEqual(erreur.exception.code, "email_non_verifie")
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(CodeVerificationEmail.objects.count(), 0)

    def test_connexion_email_verifie_et_validation(self):
        self.marquer_email_verifie()
        date_verification = self.proprietaire.email_verifie_le
        demande = self.envoyer(usage=UsageCodeEmail.CONNEXION)
        resultat = self.verifier(
            demande, moment=self.instant + timedelta(seconds=10),
        )
        demande.refresh_from_db()
        self.proprietaire.refresh_from_db()
        self.assertEqual(resultat.pk, self.proprietaire.pk)
        self.assertIsNotNone(demande.utilise_le)
        self.assertEqual(self.proprietaire.email_verifie_le, date_verification)

    def test_inscription_email_deja_verifie_refusee(self):
        self.marquer_email_verifie()
        with self.assertRaises(ValidationError) as erreur:
            self.envoyer()
        self.assertEqual(erreur.exception.code, "email_deja_verifie")
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(CodeVerificationEmail.objects.count(), 0)

    # Renvoi et limites d'envoi
    def test_renvoi_avant_soixante_secondes_refuse(self):
        demande = self.envoyer()
        with self.assertRaises(ValidationError) as erreur:
            self.envoyer(moment=self.instant + timedelta(seconds=59))
        self.assertEqual(erreur.exception.code, "renvoi_trop_rapide")
        demande.refresh_from_db()
        self.proprietaire.refresh_from_db()
        self.assertIsNone(demande.invalide_le)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(CodeVerificationEmail.objects.count(), 1)
        self.assertEqual(self.proprietaire.codes_envois_fenetre, 1)

    def test_renvoi_autorise_invalide_ancien_code(self):
        ancienne = self.envoyer()
        moment = self.instant + timedelta(seconds=60)
        nouvelle = self.envoyer(moment=moment)
        ancienne.refresh_from_db()
        nouvelle.refresh_from_db()
        self.assertNotEqual(ancienne.pk, nouvelle.pk)
        self.assertIsNotNone(ancienne.invalide_le)
        self.assertIsNone(nouvelle.invalide_le)
        self.assertEqual(len(mail.outbox), 2)
        with self.assertRaises(ValidationError) as erreur:
            self.verifier(ancienne, moment=moment)
        self.assertEqual(erreur.exception.code, "code_indisponible")

    def test_sixieme_demande_dans_fenetre_refusee(self):
        for numero in range(5):
            self.envoyer(moment=self.instant + timedelta(seconds=numero * 61))
        with self.assertRaises(ValidationError) as erreur:
            self.envoyer(moment=self.instant + timedelta(seconds=305))
        self.assertEqual(erreur.exception.code, "limite_envois")
        self.proprietaire.refresh_from_db()
        self.assertEqual(len(mail.outbox), 5)
        self.assertEqual(CodeVerificationEmail.objects.count(), 5)
        self.assertEqual(self.proprietaire.codes_envois_fenetre, 5)

    def test_nouvelle_fenetre_reinitialise_compteurs(self):
        self.envoyer()
        Proprietaire.objects.filter(pk=self.proprietaire.pk).update(
            codes_envois_fenetre=5,
            codes_echecs_fenetre=10,
            codes_bloque_jusqua=self.instant + timedelta(hours=1),
        )
        moment = self.instant + timedelta(hours=1)
        self.envoyer(moment=moment)
        self.proprietaire.refresh_from_db()
        self.assertEqual(self.proprietaire.codes_fenetre_debut, moment)
        self.assertEqual(self.proprietaire.codes_envois_fenetre, 1)
        self.assertEqual(self.proprietaire.codes_echecs_fenetre, 0)
        self.assertIsNone(self.proprietaire.codes_bloque_jusqua)

    # Échecs du backend email
    def test_erreur_smtp_conserve_demande_et_compteur(self):
        with patch("credit.email_services.send_mail",
                   side_effect=SMTPException("Erreur SMTP simulée")):
            with self.assertRaises(ValidationError) as erreur:
                self.envoyer()
        self.assertEqual(erreur.exception.code, "envoi_email_echoue")
        demande = CodeVerificationEmail.objects.get()
        self.proprietaire.refresh_from_db()
        self.assertIsNone(demande.envoye_le)
        self.assertIsNotNone(demande.invalide_le)
        self.assertEqual(self.proprietaire.codes_envois_fenetre, 1)
        self.assertIsNone(self.proprietaire.code_dernier_envoi_le)
        with self.assertRaises(ValidationError) as erreur:
            self.envoyer(moment=self.instant + timedelta(seconds=10))
        self.assertEqual(erreur.exception.code, "renvoi_trop_rapide")

    def test_backend_retournant_zero_refuse(self):
        with patch("credit.email_services.send_mail", return_value=0):
            with self.assertRaises(ValidationError) as erreur:
                self.envoyer()
        self.assertEqual(erreur.exception.code, "envoi_email_echoue")
        demande = CodeVerificationEmail.objects.get()
        self.assertIsNone(demande.envoye_le)
        self.assertIsNotNone(demande.invalide_le)

    # Validation et compteurs d'échec
    def test_validation_inscription_verifie_email(self):
        demande = self.envoyer()
        moment = self.instant + timedelta(seconds=20)
        resultat = self.verifier(demande, moment=moment)
        demande.refresh_from_db()
        self.proprietaire.refresh_from_db()
        self.assertEqual(resultat.pk, self.proprietaire.pk)
        self.assertEqual(demande.utilise_le, moment)
        self.assertEqual(self.proprietaire.email_verifie_le, moment)
        self.assertTrue(self.proprietaire.email_est_verifie)
        self.assertEqual(demande.tentatives, 0)
        self.assertEqual(self.proprietaire.codes_echecs_fenetre, 0)
        essai = Abonnement.objects.get(proprietaire=self.proprietaire)
        self.assertEqual(essai.type_offre_applique, TypeOffreAbonnement.ESSAI)
        self.assertEqual(essai.debut_le, self.proprietaire.cree_le)
        self.assertEqual(essai.echeance_le, essai.debut_le + timedelta(days=30))
        self.assertTrue(ecriture_metier_autorisee(
            self.proprietaire, maintenant=moment,
        ))

    def test_mauvais_code_conserve_echec_apres_exception(self):
        demande = self.envoyer()
        with self.assertRaises(ValidationError) as erreur:
            self.verifier(demande, code="999999")
        self.assertEqual(erreur.exception.code, "code_incorrect")
        demande.refresh_from_db()
        self.proprietaire.refresh_from_db()
        self.assertEqual(demande.tentatives, 1)
        self.assertIsNone(demande.utilise_le)
        self.assertEqual(self.proprietaire.codes_echecs_fenetre, 1)
        self.assertIsNone(self.proprietaire.email_verifie_le)
        self.assertEqual(Abonnement.objects.count(), 0)

    def test_code_mal_forme_compte_comme_echec(self):
        demande = self.envoyer()
        with self.assertRaises(ValidationError) as erreur:
            self.verifier(demande, code="01234x")
        self.assertEqual(erreur.exception.code, "code_incorrect")
        demande.refresh_from_db()
        self.proprietaire.refresh_from_db()
        self.assertEqual(demande.tentatives, 1)
        self.assertEqual(self.proprietaire.codes_echecs_fenetre, 1)

    def test_cinq_echecs_invalident_code(self):
        demande = self.envoyer()
        for numero in range(5):
            with self.subTest(tentative=numero + 1):
                with self.assertRaises(ValidationError):
                    self.verifier(demande, code="999999")
                demande.refresh_from_db()
                self.assertEqual(demande.tentatives, numero + 1)
        self.assertIsNotNone(demande.invalide_le)
        with self.assertRaises(ValidationError) as erreur:
            self.verifier(demande)
        self.assertEqual(erreur.exception.code, "code_indisponible")
        demande.refresh_from_db()
        self.assertEqual(demande.tentatives, 5)
        self.assertIsNone(demande.utilise_le)

    def test_dix_echecs_cumules_bloquent_verification_et_envoi(self):
        premiere = self.envoyer()
        for _ in range(5):
            with self.assertRaises(ValidationError):
                self.verifier(premiere, code="999999")
        moment = self.instant + timedelta(seconds=61)
        seconde = self.envoyer(moment=moment)
        for _ in range(5):
            with self.assertRaises(ValidationError):
                self.verifier(seconde, code="999999", moment=moment)
        self.proprietaire.refresh_from_db()
        self.assertEqual(self.proprietaire.codes_echecs_fenetre, 10)
        self.assertEqual(
            self.proprietaire.codes_bloque_jusqua,
            self.instant + timedelta(hours=1),
        )
        with self.assertRaises(ValidationError) as erreur:
            self.verifier(seconde, moment=moment)
        self.assertEqual(erreur.exception.code, "verification_bloquee")
        with self.assertRaises(ValidationError) as erreur:
            self.envoyer(moment=self.instant + timedelta(seconds=122))
        self.assertEqual(erreur.exception.code, "verification_bloquee")

    # Expiration et usage unique
    def test_code_expire_refuse_sans_verifier_email(self):
        demande = self.envoyer()
        with self.assertRaises(ValidationError) as erreur:
            self.verifier(demande, moment=self.instant + timedelta(minutes=5))
        self.assertEqual(erreur.exception.code, "code_indisponible")
        demande.refresh_from_db()
        self.proprietaire.refresh_from_db()
        self.assertIsNone(demande.utilise_le)
        self.assertIsNone(self.proprietaire.email_verifie_le)
        self.assertEqual(demande.tentatives, 0)
        self.assertEqual(Abonnement.objects.count(), 0)

    def test_code_connexion_ne_peut_pas_etre_reutilise(self):
        self.marquer_email_verifie()
        demande = self.envoyer(usage=UsageCodeEmail.CONNEXION)
        self.verifier(demande)
        demande.refresh_from_db()
        date_utilisation = demande.utilise_le
        with self.assertRaises(ValidationError) as erreur:
            self.verifier(demande)
        self.assertEqual(erreur.exception.code, "code_indisponible")
        demande.refresh_from_db()
        self.assertEqual(demande.utilise_le, date_utilisation)

    # Propriétaire et adresse destinataire
    def test_demande_autre_proprietaire_refusee(self):
        demande = self.envoyer()
        with self.assertRaises(ValidationError) as erreur:
            self.verifier(demande, proprietaire=self.autre_proprietaire)
        self.assertEqual(erreur.exception.code, "demande_introuvable")
        demande.refresh_from_db()
        self.proprietaire.refresh_from_db()
        self.autre_proprietaire.refresh_from_db()
        self.assertEqual(demande.tentatives, 0)
        self.assertIsNone(demande.utilise_le)
        self.assertIsNone(self.proprietaire.email_verifie_le)
        self.assertIsNone(self.autre_proprietaire.email_verifie_le)

    def test_changement_email_invalide_demande(self):
        demande = self.envoyer()
        Proprietaire.objects.filter(pk=self.proprietaire.pk).update(
            email="nouvelle-adresse@example.com",
        )
        with self.assertRaises(ValidationError) as erreur:
            self.verifier(demande)
        self.assertEqual(erreur.exception.code, "email_modifie")
        demande.refresh_from_db()
        self.proprietaire.refresh_from_db()
        self.assertIsNotNone(demande.invalide_le)
        self.assertIsNone(demande.utilise_le)
        self.assertIsNone(self.proprietaire.email_verifie_le)

    def test_compte_ou_espace_desactive_refuse(self):
        demande = self.envoyer()
        for cas in ("compte", "espace", "statut_equipe"):
            with self.subTest(cas=cas):
                get_user_model().objects.filter(pk=self.utilisateur.pk).update(
                    is_active=True, is_staff=False,
                )
                Proprietaire.objects.filter(pk=self.proprietaire.pk).update(actif=True)
                if cas == "compte":
                    get_user_model().objects.filter(pk=self.utilisateur.pk).update(is_active=False)
                elif cas == "espace":
                    Proprietaire.objects.filter(pk=self.proprietaire.pk).update(actif=False)
                else:
                    get_user_model().objects.filter(pk=self.utilisateur.pk).update(is_staff=True)
                with self.assertRaises(PermissionDenied):
                    self.envoyer(moment=self.instant + timedelta(seconds=61))
                with self.assertRaises(PermissionDenied):
                    self.verifier(demande)
                demande.refresh_from_db()
                self.assertIsNone(demande.utilise_le)
                self.assertEqual(demande.tentatives, 0)
                self.assertEqual(CodeVerificationEmail.objects.count(), 1)

    # Nouveaux tests de l'essai automatique
    def test_verification_tardive_essai_depuis_inscription(self):
        inscription = self.instant - timedelta(days=5)
        Proprietaire.objects.filter(pk=self.proprietaire.pk).update(cree_le=inscription)
        demande = self.envoyer()
        self.verifier(demande)
        essai = Abonnement.objects.get(proprietaire=self.proprietaire)
        self.assertEqual(essai.debut_le, inscription)
        self.assertEqual(essai.echeance_le - self.instant, timedelta(days=25))
        self.assertTrue(ecriture_metier_autorisee(self.proprietaire, maintenant=self.instant))

    def test_configuration_absente_annule_activation_sans_consommation(self):
        self.parametres.delete()
        demande = self.envoyer()
        with self.assertLogs("credit.email_services", level="WARNING"):
            with self.assertRaises(ValidationError) as erreur:
                self.verifier(demande)
        self.assertEqual(erreur.exception.code, "activation_essai_indisponible")
        self.verifier_activation_annulee(demande)
        preparer_configuration_essai()
        self.verifier(demande, moment=self.instant + timedelta(seconds=1))
        demande.refresh_from_db()
        self.assertIsNotNone(demande.utilise_le)
        self.assertEqual(Abonnement.objects.count(), 1)

    def test_offre_essai_absente_annule_activation(self):
        self.offre_essai.delete()
        demande = self.envoyer()
        with self.assertLogs("credit.email_services", level="WARNING"):
            with self.assertRaises(ValidationError) as erreur:
                self.verifier(demande)
        self.assertEqual(erreur.exception.code, "activation_essai_indisponible")
        self.verifier_activation_annulee(demande)

    def test_essai_desactive_verifie_email_sans_periode(self):
        self.parametres.essai_active = False
        self.parametres.save(update_fields=["essai_active"])
        demande = self.envoyer()
        self.verifier(demande)
        demande.refresh_from_db()
        self.proprietaire.refresh_from_db()
        self.assertTrue(self.proprietaire.email_est_verifie)
        self.assertIsNotNone(demande.utilise_le)
        self.assertEqual(Abonnement.objects.count(), 0)
        self.assertFalse(ecriture_metier_autorisee(self.proprietaire, maintenant=self.instant))

    def test_historique_payant_ne_recoit_pas_essai(self):
        offre = OffreAbonnement.objects.create(
            code="mensuelle", nom="Mensuelle",
            type_offre=TypeOffreAbonnement.MENSUELLE,
            prix=Decimal("3000"), active=True,
        )
        Abonnement.objects.create(
            proprietaire=self.proprietaire, offre=offre,
            nom_offre_applique=offre.nom,
            type_offre_applique=offre.type_offre,
            prix_applique=offre.prix,
            debut_le=self.instant - timedelta(days=1),
            echeance_le=self.instant + timedelta(days=29),
            fin_grace_le=self.instant + timedelta(days=32),
        )
        avant = list(Abonnement.objects.values())
        demande = self.envoyer()
        self.verifier(demande)
        self.proprietaire.refresh_from_db()
        self.assertTrue(self.proprietaire.email_est_verifie)
        self.assertEqual(list(Abonnement.objects.values()), avant)

    def test_essai_existant_non_prolonge_apres_nouvelle_verification(self):
        premiere = self.envoyer()
        self.verifier(premiere)
        avant = list(Abonnement.objects.values())
        Proprietaire.objects.filter(pk=self.proprietaire.pk).update(email_verifie_le=None)
        self.proprietaire.refresh_from_db()
        moment = self.instant + timedelta(seconds=61)
        seconde = self.envoyer(moment=moment)
        self.verifier(seconde, moment=moment)
        self.assertEqual(list(Abonnement.objects.values()), avant)
        self.assertEqual(Abonnement.objects.count(), 1)

    def test_connexion_ne_cree_pas_essai_sans_historique(self):
        self.marquer_email_verifie()
        demande = self.envoyer(usage=UsageCodeEmail.CONNEXION)
        self.verifier(demande)
        self.assertEqual(Abonnement.objects.count(), 0)

    def test_connexion_ne_prolonge_pas_essai_existant(self):
        inscription = self.envoyer()
        self.verifier(inscription)
        self.proprietaire.refresh_from_db()
        avant = list(Abonnement.objects.values())
        moment = self.instant + timedelta(seconds=61)
        connexion = self.envoyer(usage=UsageCodeEmail.CONNEXION, moment=moment)
        self.verifier(connexion, moment=moment)
        self.assertEqual(list(Abonnement.objects.values()), avant)

    def test_echec_apres_creation_essai_annule_tout(self):
        demande = self.envoyer()

        def creer_puis_refuser(**kwargs):
            attribuer_essai_gratuit(**kwargs)
            raise ValidationError("Échec simulé après création de l'essai.")

        with patch("credit.email_services.attribuer_essai_gratuit",
                   side_effect=creer_puis_refuser):
            with self.assertLogs("credit.email_services", level="WARNING"):
                with self.assertRaises(ValidationError) as erreur:
                    self.verifier(demande)
        self.assertEqual(erreur.exception.code, "activation_essai_indisponible")
        self.verifier_activation_annulee(demande)
