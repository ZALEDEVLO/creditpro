from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.utils import timezone

from credit import (
    paiement_services,
    reglement_fournisseur_services,
    services,
)
from credit.models import (
    Abonnement,
    Client,
    Dette,
    DetteFournisseur,
    Fournisseur,
    ModePaiement,
    Paiement,
    Proprietaire,
    ReglementFournisseur,
    StatutPaiement,
)
from credit.tests.abonnement_fixtures import (
    preparer_abonnements_mouvements,
)


class MouvementsAbonnementServicesTests(TestCase):
    """Vérifie l'abonnement dans les quatre circuits de services."""

    @classmethod
    def setUpTestData(cls):
        cls.maintenant = timezone.now()
        cls.date_test = date(2026, 10, 6)

        cls.utilisateur = get_user_model().objects.create_user(
            username="mouvements_abonnement",
            password=None,
        )

        cls.proprietaire = Proprietaire.objects.create(
            utilisateur=cls.utilisateur,
            nom="Propriétaire des tests d'abonnement",
            email="mouvements.abonnement@example.com",
            email_verifie_le=cls.maintenant - timedelta(days=2),
        )

        cls.client_metier = Client.objects.create(
            proprietaire=cls.proprietaire,
            nom="Client abonnement",
            telephone="770000010",
        )

        cls.fournisseur = Fournisseur.objects.create(
            proprietaire=cls.proprietaire,
            nom="Fournisseur abonnement",
            telephone="770000011",
        )

        cls.dette_client = Dette.objects.create(
            client=cls.client_metier,
            date=cls.date_test,
            montant=Decimal("100000"),
        )

        cls.dette_fournisseur = DetteFournisseur.objects.create(
            fournisseur=cls.fournisseur,
            date=cls.date_test,
            montant=Decimal("80000"),
        )

        preparer_abonnements_mouvements(
            cls.proprietaire,
        )

    def setUp(self):
        # Fige uniquement l'heure, pas la décision d'autorisation.
        horloge = patch(
            "credit.abonnement_acces_services.timezone.now",
            return_value=self.maintenant,
        )
        horloge.start()
        self.addCleanup(horloge.stop)

    def circuits(self):
        return (
            {
                "nom": "encaissement_specialise",
                "dette": self.dette_client,
                "modele": Paiement,
                "enregistrer": paiement_services.enregistrer_encaissement,
                "annuler": paiement_services.annuler_encaissement,
                "cle_annulation": "paiement_id",
                "specialise": True,
                "exception": ValidationError,
            },
            {
                "nom": "reglement_specialise",
                "dette": self.dette_fournisseur,
                "modele": ReglementFournisseur,
                "enregistrer": (
                    reglement_fournisseur_services
                    .enregistrer_reglement_fournisseur
                ),
                "annuler": (
                    reglement_fournisseur_services
                    .annuler_reglement_fournisseur
                ),
                "cle_annulation": "reglement_id",
                "specialise": True,
                "exception": ValidationError,
            },
            {
                "nom": "encaissement_commun",
                "dette": self.dette_client,
                "modele": Paiement,
                "enregistrer": services.enregistrer_encaissement,
                "annuler": services.annuler_encaissement,
                "cle_annulation": "paiement_id",
                "specialise": False,
                "exception": PermissionDenied,
            },
            {
                "nom": "reglement_commun",
                "dette": self.dette_fournisseur,
                "modele": ReglementFournisseur,
                "enregistrer": services.enregistrer_reglement_fournisseur,
                "annuler": services.annuler_reglement_fournisseur,
                "cle_annulation": "reglement_id",
                "specialise": False,
                "exception": PermissionDenied,
            },
        )

    def definir_periode(self, *, debut, echeance, fin_grace):
        nombre = Abonnement.objects.filter(
            proprietaire=self.proprietaire,
        ).update(
            debut_le=debut,
            echeance_le=echeance,
            fin_grace_le=fin_grace,
        )

        self.assertEqual(nombre, 1)

    def enregistrer(self, circuit):
        arguments = {
            "dette_id": circuit["dette"].pk,
            "montant": Decimal("10000"),
            "date_paiement": self.date_test,
            "mode_paiement": ModePaiement.ESPECES,
            "reference": "REF-ABONNEMENT",
            "note_interne": "Test de contrôle d'abonnement",
        }

        if circuit["specialise"]:
            arguments["proprietaire_id"] = self.proprietaire.pk
        else:
            arguments["utilisateur"] = self.utilisateur

        return circuit["enregistrer"](**arguments)

    def annuler(self, circuit, mouvement):
        arguments = {
            circuit["cle_annulation"]: mouvement.pk,
        }

        if circuit["specialise"]:
            arguments["proprietaire_id"] = self.proprietaire.pk
            arguments["motif_annulation"] = "Erreur de saisie"
        else:
            arguments["utilisateur"] = self.utilisateur
            arguments["motif"] = "Erreur de saisie"

        return circuit["annuler"](**arguments)

    def verifier_refus_sans_modification(self):
        for circuit in self.circuits():
            with self.subTest(circuit=circuit["nom"]):
                modele = circuit["modele"]
                dette = circuit["dette"]

                # Prépare un mouvement existant sans passer
                # par le service dont on teste le refus.
                mouvement = modele.objects.create(
                    dette=dette,
                    montant=Decimal("10000"),
                    date_paiement=self.date_test,
                    mode_paiement=ModePaiement.ESPECES,
                    statut=StatutPaiement.VALIDE,
                    reference="REF-HISTORIQUE",
                    note_interne="Mouvement à conserver",
                )

                dette.refresh_from_db()

                compte_avant = modele.objects.count()
                solde_avant = dette.solde
                total_paye_avant = dette.total_paye
                total_recu_avant = self.client_metier.total_recu
                total_verse_avant = self.fournisseur.total_verse

                historique_avant = (
                    modele.objects.values().get(pk=mouvement.pk)
                )

                with self.assertRaises(
                    circuit["exception"],
                ) as erreur_creation:
                    self.enregistrer(circuit)

                if circuit["specialise"]:
                    self.assertEqual(
                        erreur_creation.exception.code,
                        "abonnement_non_valable",
                    )

                with self.assertRaises(
                    circuit["exception"],
                ) as erreur_annulation:
                    self.annuler(circuit, mouvement)

                if circuit["specialise"]:
                    self.assertEqual(
                        erreur_annulation.exception.code,
                        "abonnement_non_valable",
                    )

                dette.refresh_from_db()
                mouvement.refresh_from_db()

                self.assertEqual(
                    modele.objects.count(),
                    compte_avant,
                )
                self.assertEqual(
                    modele.objects.values().get(pk=mouvement.pk),
                    historique_avant,
                )
                self.assertEqual(
                    mouvement.statut,
                    StatutPaiement.VALIDE,
                )
                self.assertEqual(mouvement.motif_annulation, "")
                self.assertIsNone(mouvement.annule_le)
                self.assertEqual(dette.solde, solde_avant)
                self.assertEqual(
                    dette.total_paye,
                    total_paye_avant,
                )
                self.assertEqual(
                    self.client_metier.total_recu,
                    total_recu_avant,
                )
                self.assertEqual(
                    self.fournisseur.total_verse,
                    total_verse_avant,
                )

    def verifier_operations_autorisees(self):
        for circuit in self.circuits():
            with self.subTest(circuit=circuit["nom"]):
                modele = circuit["modele"]
                dette = circuit["dette"]

                dette.refresh_from_db()

                compte_avant = modele.objects.count()
                solde_avant = dette.solde
                total_paye_avant = dette.total_paye

                mouvement = self.enregistrer(circuit)

                mouvement.refresh_from_db()
                dette.refresh_from_db()

                self.assertEqual(
                    mouvement.statut,
                    StatutPaiement.VALIDE,
                )
                self.assertEqual(
                    dette.solde,
                    solde_avant - Decimal("10000"),
                )
                self.assertEqual(
                    dette.total_paye,
                    total_paye_avant + Decimal("10000"),
                )

                resultat = self.annuler(circuit, mouvement)

                mouvement.refresh_from_db()
                dette.refresh_from_db()

                self.assertEqual(resultat.pk, mouvement.pk)
                self.assertEqual(
                    mouvement.statut,
                    StatutPaiement.ANNULE,
                )
                self.assertEqual(
                    mouvement.motif_annulation,
                    "Erreur de saisie",
                )
                self.assertIsNotNone(mouvement.annule_le)
                self.assertEqual(dette.solde, solde_avant)
                self.assertEqual(
                    dette.total_paye,
                    total_paye_avant,
                )
                self.assertEqual(
                    modele.objects.count(),
                    compte_avant + 1,
                )

    # --------------------------------------------------
    # Refus
    # --------------------------------------------------
    def test_absence_abonnement_autorisee(self):
        Abonnement.objects.filter(
            proprietaire=self.proprietaire,
        ).delete()

        self.verifier_operations_autorisees()

    def test_abonnement_futur_autorise(self):
        self.definir_periode(
            debut=self.maintenant + timedelta(days=1),
            echeance=self.maintenant + timedelta(days=31),
            fin_grace=self.maintenant + timedelta(days=34),
        )

        self.verifier_operations_autorisees()

    def test_abonnement_annule_autorise(self):
        nombre = Abonnement.objects.filter(
            proprietaire=self.proprietaire,
        ).update(
            annule_le=self.maintenant - timedelta(minutes=1),
            motif_annulation="Annulation de la période pour le test",
        )

        self.assertEqual(nombre, 1)

        self.verifier_operations_autorisees()

    def test_abonnement_apres_fin_grace_autorise(self):
        self.definir_periode(
            debut=self.maintenant - timedelta(days=40),
            echeance=self.maintenant - timedelta(days=10),
            fin_grace=self.maintenant - timedelta(days=7),
        )

        self.verifier_operations_autorisees()

    def test_fin_grace_exacte_autorisee(self):
        self.definir_periode(
            debut=self.maintenant - timedelta(days=33),
            echeance=self.maintenant - timedelta(days=3),
            fin_grace=self.maintenant,
        )

        self.verifier_operations_autorisees()

    # --------------------------------------------------
    # Autorisations
    # --------------------------------------------------
    def test_periode_grace_autorise_operations(self):
        self.definir_periode(
            debut=self.maintenant - timedelta(days=31),
            echeance=self.maintenant - timedelta(days=1),
            fin_grace=self.maintenant + timedelta(days=2),
        )

        self.verifier_operations_autorisees()

    def test_debut_exact_autorise_operations(self):
        self.definir_periode(
            debut=self.maintenant,
            echeance=self.maintenant + timedelta(days=30),
            fin_grace=self.maintenant + timedelta(days=33),
        )

        self.verifier_operations_autorisees()