from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.http import Http404
from django.test import TestCase
from django.utils import timezone

from credit.models import (
    DetteFournisseur,
    Fournisseur,
    ModePaiement,
    Proprietaire,
    ReglementFournisseur,
    StatutPaiement,
)
from credit.reglement_fournisseur_services import (
    annuler_reglement_fournisseur,
    enregistrer_reglement_fournisseur,
)
from credit.tests.abonnement_fixtures import (
    preparer_abonnements_mouvements,
)


class ReglementFournisseurServicesTests(TestCase):
    """Teste le service fournisseur utilisé par les vues."""

    @classmethod
    def setUpTestData(cls):
        cls.date_test = date(2026, 10, 6)
        User = get_user_model()

        cls.utilisateur = User.objects.create_user(
            username="service_fournisseur_principal",
            password=None,
        )

        cls.proprietaire = Proprietaire.objects.create(
            utilisateur=cls.utilisateur,
            nom="Propriétaire principal",
            email="principal@example.com",
            email_verifie_le=timezone.now(),
        )

        cls.fournisseur = Fournisseur.objects.create(
            proprietaire=cls.proprietaire,
            nom="Fournisseur principal",
            telephone="770000001",
        )

        cls.dette = DetteFournisseur.objects.create(
            fournisseur=cls.fournisseur,
            date=cls.date_test,
            montant=Decimal("80000"),
        )

        cls.autre_utilisateur = User.objects.create_user(
            username="service_fournisseur_autre",
            password=None,
        )

        cls.autre_proprietaire = Proprietaire.objects.create(
            utilisateur=cls.autre_utilisateur,
            nom="Autre propriétaire",
            email="autre@example.com",
            email_verifie_le=timezone.now(),
        )

        cls.autre_fournisseur = Fournisseur.objects.create(
            proprietaire=cls.autre_proprietaire,
            nom="Autre fournisseur",
            telephone="770000002",
        )

        cls.autre_dette = DetteFournisseur.objects.create(
            fournisseur=cls.autre_fournisseur,
            date=cls.date_test,
            montant=Decimal("90000"),
        )

        preparer_abonnements_mouvements(
            cls.proprietaire,
            cls.autre_proprietaire,
        )

    def enregistrer(self, **options):
        arguments = {
            "proprietaire_id": self.proprietaire.pk,
            "dette_id": self.dette.pk,
            "montant": Decimal("10000"),
            "date_paiement": self.date_test,
            "mode_paiement": ModePaiement.ESPECES,
            "reference": "",
            "note_interne": "",
        }
        arguments.update(options)

        return enregistrer_reglement_fournisseur(**arguments)

    def annuler(self, reglement, **options):
        arguments = {
            "proprietaire_id": self.proprietaire.pk,
            "reglement_id": reglement.pk,
            "motif_annulation": "Erreur de saisie",
        }
        arguments.update(options)

        return annuler_reglement_fournisseur(**arguments)

    def verifier_espace_refuse(self):
        """Vérifie le refus de création et d'annulation."""

        reglement = ReglementFournisseur.objects.create(
            dette=self.dette,
            montant=Decimal("10000"),
            date_paiement=self.date_test,
            mode_paiement=ModePaiement.ESPECES,
            statut=StatutPaiement.VALIDE,
        )
        solde_avant = self.dette.solde

        with self.assertRaises(ValidationError):
            self.enregistrer()

        with self.assertRaises(ValidationError):
            self.annuler(reglement)

        reglement.refresh_from_db()

        self.assertEqual(
            ReglementFournisseur.objects.count(),
            1,
        )
        self.assertEqual(
            reglement.statut,
            StatutPaiement.VALIDE,
        )
        self.assertEqual(reglement.motif_annulation, "")
        self.assertIsNone(reglement.annule_le)
        self.assertEqual(self.dette.solde, solde_avant)

    # --------------------------------------------------
    # Enregistrement
    # --------------------------------------------------
    def test_enregistrement_partiel(self):
        reglement = self.enregistrer(
            reference="REF-FOURNISSEUR",
            note_interne="Note de test",
        )
        reglement.refresh_from_db()

        self.assertEqual(reglement.dette_id, self.dette.pk)
        self.assertEqual(reglement.montant, Decimal("10000"))
        self.assertEqual(reglement.date_paiement, self.date_test)
        self.assertEqual(
            reglement.mode_paiement,
            ModePaiement.ESPECES,
        )
        self.assertEqual(
            reglement.statut,
            StatutPaiement.VALIDE,
        )
        self.assertEqual(reglement.reference, "REF-FOURNISSEUR")
        self.assertEqual(reglement.note_interne, "Note de test")
        self.assertEqual(self.dette.total_paye, Decimal("10000"))
        self.assertEqual(self.dette.solde, Decimal("70000"))
        self.assertEqual(
            self.fournisseur.total_verse,
            Decimal("10000"),
        )
        self.assertEqual(ReglementFournisseur.objects.count(), 1)

    def test_enregistrement_integral(self):
        self.enregistrer(montant=Decimal("80000"))

        self.assertEqual(self.dette.solde, Decimal("0"))
        self.assertTrue(self.dette.est_soldee)
        self.assertEqual(ReglementFournisseur.objects.count(), 1)

    def test_depassement_du_solde_refuse(self):
        self.enregistrer(montant=Decimal("10000"))

        with self.assertRaises(ValidationError):
            self.enregistrer(montant=Decimal("70001"))

        self.assertEqual(self.dette.solde, Decimal("70000"))
        self.assertEqual(ReglementFournisseur.objects.count(), 1)

    def test_reglement_sur_dette_soldee_refuse(self):
        self.enregistrer(montant=Decimal("80000"))

        with self.assertRaises(ValidationError):
            self.enregistrer(montant=Decimal("1"))

        self.assertEqual(self.dette.solde, Decimal("0"))
        self.assertEqual(ReglementFournisseur.objects.count(), 1)

    def test_montants_invalides_refuses(self):
        montants = (
            Decimal("0"),
            Decimal("-1"),
            Decimal("1000.50"),
            Decimal("100000000000000"),
            "abc",
            "",
            None,
            Decimal("NaN"),
            Decimal("Infinity"),
            Decimal("-Infinity"),
        )

        for montant in montants:
            with self.subTest(montant=montant):
                with self.assertRaises(ValidationError):
                    self.enregistrer(montant=montant)

                self.assertEqual(
                    ReglementFournisseur.objects.count(),
                    0,
                )
                self.assertEqual(
                    self.dette.solde,
                    Decimal("80000"),
                )

    def test_mode_invalide_refuse(self):
        with self.assertRaises(ValidationError):
            self.enregistrer(mode_paiement="inconnu")

        self.assertEqual(ReglementFournisseur.objects.count(), 0)

    def test_dette_inexistante_refusee(self):
        with self.assertRaises(Http404):
            self.enregistrer(dette_id=-1)

        self.assertEqual(ReglementFournisseur.objects.count(), 0)

    def test_dette_etrangere_refusee(self):
        with self.assertRaises(Http404):
            self.enregistrer(dette_id=self.autre_dette.pk)

        self.assertEqual(ReglementFournisseur.objects.count(), 0)
        self.assertEqual(self.autre_dette.solde, Decimal("90000"))

    def test_fournisseur_inactif_reste_payable(self):
        Fournisseur.objects.filter(
            pk=self.fournisseur.pk,
        ).update(actif=False)

        reglement = self.enregistrer()

        self.assertEqual(reglement.dette_id, self.dette.pk)
        self.assertEqual(self.dette.solde, Decimal("70000"))

    # --------------------------------------------------
    # Annulation
    # --------------------------------------------------
    def test_annulation_conserve_historique_et_retablit_solde(self):
        reglement = self.enregistrer()
        pk_initial = reglement.pk

        date_avant = timezone.now()

        resultat = self.annuler(
            reglement,
            motif_annulation="  Erreur de saisie  ",
        )

        date_apres = timezone.now()

        reglement.refresh_from_db()

        self.assertEqual(resultat.pk, pk_initial)
        self.assertEqual(reglement.pk, pk_initial)
        self.assertEqual(reglement.montant, Decimal("10000"))
        self.assertEqual(
            reglement.statut,
            StatutPaiement.ANNULE,
        )
        self.assertEqual(
            reglement.motif_annulation,
            "Erreur de saisie",
        )
        self.assertIsNotNone(reglement.annule_le)
        self.assertGreaterEqual(reglement.annule_le, date_avant)
        self.assertLessEqual(reglement.annule_le, date_apres)
        self.assertEqual(self.dette.total_paye, Decimal("0"))
        self.assertEqual(self.dette.solde, Decimal("80000"))
        self.assertEqual(self.fournisseur.total_verse, Decimal("0"))
        self.assertEqual(ReglementFournisseur.objects.count(), 1)

    def test_motifs_invalides_refuses(self):
        reglement = self.enregistrer()

        motifs = (
            "",
            "   ",
            "ab",
            "  ab  ",
            None,
            123,
            "a" * 2001,
        )

        for motif in motifs:
            with self.subTest(motif=motif):
                with self.assertRaises(ValidationError):
                    self.annuler(
                        reglement,
                        motif_annulation=motif,
                    )

                reglement.refresh_from_db()

                self.assertEqual(
                    reglement.statut,
                    StatutPaiement.VALIDE,
                )
                self.assertEqual(reglement.motif_annulation, "")
                self.assertIsNone(reglement.annule_le)
                self.assertEqual(
                    self.dette.solde,
                    Decimal("70000"),
                )

    def test_motifs_aux_limites_acceptes(self):
        for longueur in (3, 2000):
            with self.subTest(longueur=longueur):
                reglement = self.enregistrer()
                motif = "a" * longueur

                self.annuler(
                    reglement,
                    motif_annulation=motif,
                )

                reglement.refresh_from_db()

                self.assertEqual(
                    reglement.statut,
                    StatutPaiement.ANNULE,
                )
                self.assertEqual(
                    reglement.motif_annulation,
                    motif,
                )

        self.assertEqual(self.dette.solde, Decimal("80000"))

    def test_deuxieme_annulation_conserve_motif_et_date(self):
        reglement = self.enregistrer()

        self.annuler(
            reglement,
            motif_annulation="Premier motif",
        )
        reglement.refresh_from_db()

        date_initiale = reglement.annule_le

        resultat = self.annuler(
            reglement,
            motif_annulation="Deuxième motif",
        )
        reglement.refresh_from_db()

        self.assertEqual(resultat.pk, reglement.pk)
        self.assertEqual(
            reglement.motif_annulation,
            "Premier motif",
        )
        self.assertEqual(reglement.annule_le, date_initiale)
        self.assertEqual(self.dette.solde, Decimal("80000"))
        self.assertEqual(ReglementFournisseur.objects.count(), 1)

    def test_annulation_reglement_inexistant_refusee(self):
        with self.assertRaises(Http404):
            annuler_reglement_fournisseur(
                proprietaire_id=self.proprietaire.pk,
                reglement_id=-1,
                motif_annulation="Erreur de saisie",
            )

    def test_annulation_reglement_etranger_refusee(self):
        reglement = self.enregistrer(
            proprietaire_id=self.autre_proprietaire.pk,
            dette_id=self.autre_dette.pk,
        )

        with self.assertRaises(Http404):
            self.annuler(reglement)

        reglement.refresh_from_db()

        self.assertEqual(
            reglement.statut,
            StatutPaiement.VALIDE,
        )
        self.assertIsNone(reglement.annule_le)
        self.assertEqual(
            self.autre_dette.solde,
            Decimal("80000"),
        )

    # --------------------------------------------------
    # Autorisation de l'espace
    # --------------------------------------------------
    def test_espace_desactive_refuse(self):
        Proprietaire.objects.filter(
            pk=self.proprietaire.pk,
        ).update(actif=False)

        self.verifier_espace_refuse()

    def test_compte_desactive_refuse(self):
        get_user_model().objects.filter(
            pk=self.utilisateur.pk,
        ).update(is_active=False)

        self.verifier_espace_refuse()

    def test_email_non_verifie_refuse(self):
        Proprietaire.objects.filter(
            pk=self.proprietaire.pk,
        ).update(email_verifie_le=None)

        self.verifier_espace_refuse()

    def test_email_absent_refuse(self):
        Proprietaire.objects.filter(
            pk=self.proprietaire.pk,
        ).update(
            email=None,
            email_verifie_le=None,
        )

        self.verifier_espace_refuse()

    def test_compte_staff_avec_profil_refuse(self):
        get_user_model().objects.filter(
            pk=self.utilisateur.pk,
        ).update(is_staff=True)

        self.verifier_espace_refuse()

    def test_superutilisateur_avec_profil_refuse(self):
        get_user_model().objects.filter(
            pk=self.utilisateur.pk,
        ).update(is_superuser=True)

        self.verifier_espace_refuse()

    def test_proprietaire_inexistant_refuse(self):
        with self.assertRaises(Http404):
            self.enregistrer(proprietaire_id=-1)

        reglement = self.enregistrer()

        with self.assertRaises(Http404):
            self.annuler(
                reglement,
                proprietaire_id=-1,
            )

        reglement.refresh_from_db()

        self.assertEqual(
            reglement.statut,
            StatutPaiement.VALIDE,
        )
        self.assertEqual(ReglementFournisseur.objects.count(), 1)