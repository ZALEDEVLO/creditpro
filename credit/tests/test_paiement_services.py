from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.http import Http404
from django.test import TestCase
from django.utils import timezone

from credit.models import (
    Client,
    Dette,
    ModePaiement,
    Paiement,
    Proprietaire,
    StatutPaiement,
)
from credit.paiement_services import (
    annuler_encaissement,
    enregistrer_encaissement,
)
from credit.tests.abonnement_fixtures import (
    preparer_abonnements_mouvements,
)


class PaiementServicesTests(TestCase):
    """Teste le service d'encaissement utilisé par les vues clients."""

    @classmethod
    def setUpTestData(cls):
        cls.date_test = date(2026, 10, 6)
        User = get_user_model()

        cls.utilisateur = User.objects.create_user(
            username="service_paiement_principal",
            password=None,
        )

        cls.proprietaire = Proprietaire.objects.create(
            utilisateur=cls.utilisateur,
            nom="Propriétaire principal",
            email="paiement.principal@example.com",
            email_verifie_le=timezone.now(),
        )

        cls.client_metier = Client.objects.create(
            proprietaire=cls.proprietaire,
            nom="Client principal",
            telephone="770000001",
        )

        cls.dette = Dette.objects.create(
            client=cls.client_metier,
            date=cls.date_test,
            montant=Decimal("100000"),
        )

        cls.autre_utilisateur = User.objects.create_user(
            username="service_paiement_autre",
            password=None,
        )

        cls.autre_proprietaire = Proprietaire.objects.create(
            utilisateur=cls.autre_utilisateur,
            nom="Autre propriétaire",
            email="paiement.autre@example.com",
            email_verifie_le=timezone.now(),
        )

        cls.autre_client = Client.objects.create(
            proprietaire=cls.autre_proprietaire,
            nom="Autre client",
            telephone="770000002",
        )

        cls.autre_dette = Dette.objects.create(
            client=cls.autre_client,
            date=cls.date_test,
            montant=Decimal("60000"),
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

        return enregistrer_encaissement(**arguments)

    def annuler(self, paiement, **options):
        arguments = {
            "proprietaire_id": self.proprietaire.pk,
            "paiement_id": paiement.pk,
            "motif_annulation": "Erreur de saisie",
        }
        arguments.update(options)

        return annuler_encaissement(**arguments)

    def verifier_espace_refuse(self):
        """Vérifie le refus de création et d'annulation."""

        paiement = Paiement.objects.create(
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
            self.annuler(paiement)

        paiement.refresh_from_db()

        self.assertEqual(Paiement.objects.count(), 1)
        self.assertEqual(
            paiement.statut,
            StatutPaiement.VALIDE,
        )
        self.assertEqual(paiement.motif_annulation, "")
        self.assertIsNone(paiement.annule_le)
        self.assertEqual(self.dette.solde, solde_avant)

    # --------------------------------------------------
    # Enregistrement
    # --------------------------------------------------
    def test_enregistrement_partiel(self):
        paiement = self.enregistrer(
            reference="REF-CLIENT",
            note_interne="Note de test",
        )
        paiement.refresh_from_db()

        self.assertEqual(paiement.dette_id, self.dette.pk)
        self.assertEqual(
            paiement.montant,
            Decimal("10000"),
        )
        self.assertEqual(
            paiement.date_paiement,
            self.date_test,
        )
        self.assertEqual(
            paiement.mode_paiement,
            ModePaiement.ESPECES,
        )
        self.assertEqual(
            paiement.statut,
            StatutPaiement.VALIDE,
        )
        self.assertEqual(
            paiement.reference,
            "REF-CLIENT",
        )
        self.assertEqual(
            paiement.note_interne,
            "Note de test",
        )
        self.assertEqual(
            self.dette.total_paye,
            Decimal("10000"),
        )
        self.assertEqual(
            self.dette.solde,
            Decimal("90000"),
        )
        self.assertEqual(
            self.client_metier.total_recu,
            Decimal("10000"),
        )
        self.assertEqual(Paiement.objects.count(), 1)

    def test_enregistrement_integral(self):
        self.enregistrer(
            montant=Decimal("100000"),
        )

        self.assertEqual(self.dette.solde, Decimal("0"))
        self.assertTrue(self.dette.est_soldee)
        self.assertEqual(Paiement.objects.count(), 1)

    def test_depassement_du_solde_refuse(self):
        self.enregistrer()

        with self.assertRaises(ValidationError):
            self.enregistrer(
                montant=Decimal("90001"),
            )

        self.assertEqual(
            self.dette.solde,
            Decimal("90000"),
        )
        self.assertEqual(Paiement.objects.count(), 1)

    def test_encaissement_sur_dette_soldee_refuse(self):
        self.enregistrer(
            montant=Decimal("100000"),
        )

        with self.assertRaises(ValidationError):
            self.enregistrer(
                montant=Decimal("1"),
            )

        self.assertEqual(self.dette.solde, Decimal("0"))
        self.assertEqual(Paiement.objects.count(), 1)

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
                    Paiement.objects.count(),
                    0,
                )
                self.assertEqual(
                    self.dette.solde,
                    Decimal("100000"),
                )

    def test_mode_invalide_refuse(self):
        with self.assertRaises(ValidationError):
            self.enregistrer(
                mode_paiement="inconnu",
            )

        self.assertEqual(Paiement.objects.count(), 0)

    def test_date_invalide_refusee(self):
        for valeur in (
            None,
            "",
            "date-invalide",
            "2026-02-30",
        ):
            with self.subTest(date_paiement=valeur):
                with self.assertRaises(ValidationError):
                    self.enregistrer(
                        date_paiement=valeur,
                    )

                self.assertEqual(
                    Paiement.objects.count(),
                    0,
                )

    def test_reference_trop_longue_refusee(self):
        with self.assertRaises(ValidationError):
            self.enregistrer(
                reference="R" * 101,
            )

        self.assertEqual(Paiement.objects.count(), 0)

    def test_dette_inexistante_refusee(self):
        with self.assertRaises(Http404):
            self.enregistrer(dette_id=-1)

        self.assertEqual(Paiement.objects.count(), 0)

    def test_dette_etrangere_refusee(self):
        with self.assertRaises(Http404):
            self.enregistrer(
                dette_id=self.autre_dette.pk,
            )

        self.assertEqual(Paiement.objects.count(), 0)
        self.assertEqual(
            self.autre_dette.solde,
            Decimal("60000"),
        )

    def test_client_inactif_reste_payable(self):
        Client.objects.filter(
            pk=self.client_metier.pk,
        ).update(actif=False)

        paiement = self.enregistrer()

        self.assertEqual(
            paiement.dette_id,
            self.dette.pk,
        )
        self.assertEqual(
            self.dette.solde,
            Decimal("90000"),
        )

    # --------------------------------------------------
    # Annulation
    # --------------------------------------------------
    def test_annulation_conserve_historique_et_retablit_solde(self):
        paiement = self.enregistrer()
        pk_initial = paiement.pk

        date_avant = timezone.now()

        resultat = self.annuler(
            paiement,
            motif_annulation="  Erreur de saisie  ",
        )

        date_apres = timezone.now()

        paiement.refresh_from_db()

        self.assertEqual(resultat.pk, pk_initial)
        self.assertEqual(paiement.pk, pk_initial)
        self.assertEqual(
            paiement.montant,
            Decimal("10000"),
        )
        self.assertEqual(
            paiement.statut,
            StatutPaiement.ANNULE,
        )
        self.assertEqual(
            paiement.motif_annulation,
            "Erreur de saisie",
        )
        self.assertIsNotNone(paiement.annule_le)
        self.assertGreaterEqual(
            paiement.annule_le,
            date_avant,
        )
        self.assertLessEqual(
            paiement.annule_le,
            date_apres,
        )
        self.assertEqual(
            self.dette.total_paye,
            Decimal("0"),
        )
        self.assertEqual(
            self.dette.solde,
            Decimal("100000"),
        )
        self.assertEqual(
            self.client_metier.total_recu,
            Decimal("0"),
        )
        self.assertEqual(Paiement.objects.count(), 1)

    def test_motifs_invalides_refuses(self):
        paiement = self.enregistrer()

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
                        paiement,
                        motif_annulation=motif,
                    )

                paiement.refresh_from_db()

                self.assertEqual(
                    paiement.statut,
                    StatutPaiement.VALIDE,
                )
                self.assertEqual(
                    paiement.motif_annulation,
                    "",
                )
                self.assertIsNone(paiement.annule_le)
                self.assertEqual(
                    self.dette.solde,
                    Decimal("90000"),
                )

    def test_motifs_aux_limites_acceptes(self):
        for longueur in (3, 2000):
            with self.subTest(longueur=longueur):
                paiement = self.enregistrer()
                motif = "a" * longueur

                self.annuler(
                    paiement,
                    motif_annulation=motif,
                )
                paiement.refresh_from_db()

                self.assertEqual(
                    paiement.statut,
                    StatutPaiement.ANNULE,
                )
                self.assertEqual(
                    paiement.motif_annulation,
                    motif,
                )

        self.assertEqual(
            self.dette.solde,
            Decimal("100000"),
        )

    def test_deuxieme_annulation_conserve_motif_et_date(self):
        paiement = self.enregistrer()

        self.annuler(
            paiement,
            motif_annulation="Premier motif",
        )
        paiement.refresh_from_db()

        date_initiale = paiement.annule_le

        resultat = self.annuler(
            paiement,
            motif_annulation="Deuxième motif",
        )
        paiement.refresh_from_db()

        self.assertEqual(resultat.pk, paiement.pk)
        self.assertEqual(
            paiement.motif_annulation,
            "Premier motif",
        )
        self.assertEqual(
            paiement.annule_le,
            date_initiale,
        )
        self.assertEqual(
            self.dette.solde,
            Decimal("100000"),
        )
        self.assertEqual(Paiement.objects.count(), 1)

    def test_deuxieme_annulation_sans_nouveau_motif(self):
        paiement = self.enregistrer()
        self.annuler(paiement)
        paiement.refresh_from_db()

        motif_initial = paiement.motif_annulation
        date_initiale = paiement.annule_le

        for motif in ("", None):
            with self.subTest(motif=motif):
                resultat = self.annuler(
                    paiement,
                    motif_annulation=motif,
                )
                paiement.refresh_from_db()

                self.assertEqual(
                    resultat.pk,
                    paiement.pk,
                )
                self.assertEqual(
                    paiement.motif_annulation,
                    motif_initial,
                )
                self.assertEqual(
                    paiement.annule_le,
                    date_initiale,
                )

        self.assertEqual(Paiement.objects.count(), 1)

    def test_annulation_paiement_inexistant_refusee(self):
        with self.assertRaises(Http404):
            annuler_encaissement(
                proprietaire_id=self.proprietaire.pk,
                paiement_id=-1,
                motif_annulation="Erreur de saisie",
            )

    def test_annulation_paiement_etranger_refusee(self):
        paiement = self.enregistrer(
            proprietaire_id=self.autre_proprietaire.pk,
            dette_id=self.autre_dette.pk,
        )

        with self.assertRaises(Http404):
            self.annuler(paiement)

        paiement.refresh_from_db()

        self.assertEqual(
            paiement.statut,
            StatutPaiement.VALIDE,
        )
        self.assertIsNone(paiement.annule_le)
        self.assertEqual(
            self.autre_dette.solde,
            Decimal("50000"),
        )

        self.annuler(
            paiement,
            proprietaire_id=self.autre_proprietaire.pk,
        )
        paiement.refresh_from_db()

        self.assertEqual(
            paiement.statut,
            StatutPaiement.ANNULE,
        )
        self.assertEqual(
            self.autre_dette.solde,
            Decimal("60000"),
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

        paiement = self.enregistrer()

        with self.assertRaises(Http404):
            self.annuler(
                paiement,
                proprietaire_id=-1,
            )

        paiement.refresh_from_db()

        self.assertEqual(
            paiement.statut,
            StatutPaiement.VALIDE,
        )
        self.assertEqual(Paiement.objects.count(), 1)