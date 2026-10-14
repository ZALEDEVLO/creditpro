from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.utils import timezone

from credit.models import (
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
from credit.services import (
    annuler_encaissement,
    annuler_reglement_fournisseur,
    enregistrer_encaissement,
    enregistrer_reglement_fournisseur,
)
from credit.tests.abonnement_fixtures import (
    preparer_abonnements_mouvements,
)


class ServicesFinanciersTests(TestCase):
    """Vérifie les règles financières et les accès par propriétaire."""

    @classmethod
    def setUpTestData(cls):
        cls.date_test = date(2026, 10, 6)
        User = get_user_model()

        cls.utilisateur = User.objects.create_user(
            username="proprietaire_test",
            password="MotDePasse-Test-2026!",
        )
        cls.proprietaire = Proprietaire.objects.create(
            utilisateur=cls.utilisateur,
            nom="Propriétaire de test",
            telephone="770000000",
            nom_activite="Activité de test",
        )

        cls.autre_utilisateur = User.objects.create_user(
            username="autre_proprietaire",
            password="Autre-MotDePasse-2026!",
        )
        cls.autre_proprietaire = Proprietaire.objects.create(
            utilisateur=cls.autre_utilisateur,
            nom="Autre propriétaire",
            telephone="770000001",
            nom_activite="Autre activité",
        )

        cls.utilisateur_sans_profil = User.objects.create_user(
            username="sans_profil",
            password="Sans-Profil-2026!",
        )
        cls.administrateur = User.objects.create_superuser(
            username="administrateur_test",
            email="admin@example.com",
            password="Admin-Test-2026!",
        )

        cls.client_metier = Client.objects.create(
            proprietaire=cls.proprietaire,
            nom="Awa Diop",
            telephone="771234567",
        )
        cls.fournisseur = Fournisseur.objects.create(
            proprietaire=cls.proprietaire,
            nom="Diama Services",
            telephone="771112233",
        )

        cls.dette_client = Dette.objects.create(
            client=cls.client_metier,
            date=cls.date_test,
            montant=Decimal("100000"),
            description="Dette initiale",
        )
        cls.dette_fournisseur = DetteFournisseur.objects.create(
            fournisseur=cls.fournisseur,
            date=cls.date_test,
            montant=Decimal("80000"),
            description="Dette initiale",
        )

        cls.autre_client = Client.objects.create(
            proprietaire=cls.autre_proprietaire,
            nom="Client de l'autre espace",
            telephone="772000001",
        )
        cls.autre_fournisseur = Fournisseur.objects.create(
            proprietaire=cls.autre_proprietaire,
            nom="Fournisseur de l'autre espace",
            telephone="772000002",
        )

        cls.autre_dette_client = Dette.objects.create(
            client=cls.autre_client,
            date=cls.date_test,
            montant=Decimal("60000"),
        )
        cls.autre_dette_fournisseur = DetteFournisseur.objects.create(
            fournisseur=cls.autre_fournisseur,
            date=cls.date_test,
            montant=Decimal("90000"),
        )

        preparer_abonnements_mouvements(
            cls.proprietaire,
            cls.autre_proprietaire,
        )

    def circuits(self):
        return (
            {
                "nom": "client",
                "dette": self.dette_client,
                "autre_dette": self.autre_dette_client,
                "modele": Paiement,
                "enregistrer": enregistrer_encaissement,
                "annuler": annuler_encaissement,
                "cle_annulation": "paiement_id",
            },
            {
                "nom": "fournisseur",
                "dette": self.dette_fournisseur,
                "autre_dette": self.autre_dette_fournisseur,
                "modele": ReglementFournisseur,
                "enregistrer": enregistrer_reglement_fournisseur,
                "annuler": annuler_reglement_fournisseur,
                "cle_annulation": "reglement_id",
            },
        )

    def enregistrer(self, circuit, montant="10000", **options):
        arguments = {
            "utilisateur": self.utilisateur,
            "dette_id": circuit["dette"].pk,
            "montant": montant,
            "date_paiement": self.date_test,
            "mode_paiement": ModePaiement.ESPECES,
        }
        arguments.update(options)

        return circuit["enregistrer"](**arguments)

    def annuler(
        self,
        circuit,
        mouvement,
        motif="Erreur de saisie",
        **options,
    ):
        arguments = {
            "utilisateur": self.utilisateur,
            circuit["cle_annulation"]: mouvement.pk,
            "motif": motif,
        }
        arguments.update(options)

        return circuit["annuler"](**arguments)

    def verifier_acces_refuse(self, utilisateur):
        """Vérifie le refus d'enregistrer et d'annuler sans modification."""

        for circuit in self.circuits():
            with self.subTest(circuit=circuit["nom"]):
                # Création d'un mouvement valide par l'autre propriétaire.
                mouvement = self.enregistrer(
                    circuit,
                    utilisateur=self.autre_utilisateur,
                    dette_id=circuit["autre_dette"].pk,
                )
                compte_avant = circuit["modele"].objects.count()
                solde_avant = circuit["dette"].solde
                autre_solde_avant = circuit["autre_dette"].solde

                with self.assertRaises(PermissionDenied):
                    self.enregistrer(
                        circuit,
                        utilisateur=utilisateur,
                    )

                with self.assertRaises(PermissionDenied):
                    self.annuler(
                        circuit,
                        mouvement,
                        utilisateur=utilisateur,
                    )

                mouvement.refresh_from_db()
                circuit["dette"].refresh_from_db()
                circuit["autre_dette"].refresh_from_db()

                self.assertEqual(
                    circuit["modele"].objects.count(),
                    compte_avant,
                )
                self.assertEqual(
                    mouvement.statut,
                    StatutPaiement.VALIDE,
                )
                self.assertIsNone(mouvement.annule_le)
                self.assertEqual(mouvement.motif_annulation, "")
                self.assertEqual(
                    circuit["dette"].solde,
                    solde_avant,
                )
                self.assertEqual(
                    circuit["autre_dette"].solde,
                    autre_solde_avant,
                )

    # --------------------------------------------------
    # Enregistrement et calculs
    # --------------------------------------------------
    def test_enregistrement_partiel(self):
        for circuit in self.circuits():
            with self.subTest(circuit=circuit["nom"]):
                dette = circuit["dette"]
                solde_initial = dette.solde

                mouvement = self.enregistrer(
                    circuit,
                    reference="REF-TEST",
                    note_interne="Versement de test",
                )
                mouvement.refresh_from_db()
                dette.refresh_from_db()

                self.assertEqual(mouvement.dette_id, dette.pk)
                self.assertEqual(mouvement.montant, Decimal("10000"))
                self.assertEqual(
                    mouvement.statut,
                    StatutPaiement.VALIDE,
                )
                self.assertEqual(
                    mouvement.date_paiement,
                    self.date_test,
                )
                self.assertEqual(
                    mouvement.mode_paiement,
                    ModePaiement.ESPECES,
                )
                self.assertEqual(mouvement.reference, "REF-TEST")
                self.assertEqual(
                    mouvement.note_interne,
                    "Versement de test",
                )
                self.assertEqual(
                    dette.solde,
                    solde_initial - Decimal("10000"),
                )
                self.assertEqual(circuit["modele"].objects.count(), 1)

    def test_enregistrement_integral(self):
        for circuit in self.circuits():
            with self.subTest(circuit=circuit["nom"]):
                dette = circuit["dette"]
                self.enregistrer(circuit, montant=dette.solde)
                dette.refresh_from_db()

                self.assertEqual(dette.solde, Decimal("0"))
                self.assertTrue(dette.est_soldee)
                self.assertEqual(circuit["modele"].objects.count(), 1)

    def test_depassement_du_solde_refuse(self):
        for circuit in self.circuits():
            with self.subTest(circuit=circuit["nom"]):
                dette = circuit["dette"]
                self.enregistrer(circuit)
                dette.refresh_from_db()
                solde_avant = dette.solde

                with self.assertRaises(ValidationError):
                    self.enregistrer(
                        circuit,
                        montant=solde_avant + Decimal("1"),
                    )

                dette.refresh_from_db()
                self.assertEqual(dette.solde, solde_avant)
                self.assertEqual(circuit["modele"].objects.count(), 1)

    def test_paiement_sur_dette_soldee_refuse(self):
        for circuit in self.circuits():
            with self.subTest(circuit=circuit["nom"]):
                dette = circuit["dette"]
                self.enregistrer(circuit, montant=dette.solde)

                with self.assertRaises(ValidationError):
                    self.enregistrer(circuit, montant="1")

                dette.refresh_from_db()
                self.assertEqual(dette.solde, Decimal("0"))
                self.assertEqual(circuit["modele"].objects.count(), 1)

    # --------------------------------------------------
    # Validation des données
    # --------------------------------------------------
    def test_montants_invalides_refuses_sans_creation(self):
        montants_invalides = (
            "0",
            "-1",
            "1000.50",
            "abc",
            "",
            None,
            "NaN",
            "Infinity",
            "-Infinity",
            "100000000000000",
        )

        for circuit in self.circuits():
            solde_initial = circuit["dette"].solde

            for montant in montants_invalides:
                with self.subTest(
                    circuit=circuit["nom"],
                    montant=montant,
                ):
                    with self.assertRaises(ValidationError):
                        self.enregistrer(circuit, montant=montant)

                    circuit["dette"].refresh_from_db()
                    self.assertEqual(
                        circuit["dette"].solde,
                        solde_initial,
                    )
                    self.assertEqual(
                        circuit["modele"].objects.count(),
                        0,
                    )

    def test_montant_decimal_entier_accepte(self):
        for circuit in self.circuits():
            with self.subTest(circuit=circuit["nom"]):
                mouvement = self.enregistrer(
                    circuit,
                    montant=Decimal("1000.00"),
                )
                mouvement.refresh_from_db()

                self.assertEqual(mouvement.montant, Decimal("1000"))

    def test_date_par_defaut(self):
        for circuit in self.circuits():
            with self.subTest(circuit=circuit["nom"]):
                date_avant = timezone.localdate()
                mouvement = self.enregistrer(
                    circuit,
                    date_paiement=None,
                )
                mouvement.refresh_from_db()
                date_apres = timezone.localdate()

                self.assertIn(
                    mouvement.date_paiement,
                    (date_avant, date_apres),
                )

    def test_mode_invalide_refuse_sans_creation(self):
        for circuit in self.circuits():
            with self.subTest(circuit=circuit["nom"]):
                solde_initial = circuit["dette"].solde

                with self.assertRaises(ValidationError):
                    self.enregistrer(
                        circuit,
                        mode_paiement="inconnu",
                    )

                circuit["dette"].refresh_from_db()
                self.assertEqual(
                    circuit["dette"].solde,
                    solde_initial,
                )
                self.assertEqual(circuit["modele"].objects.count(), 0)

    def test_dette_inexistante_refusee(self):
        for circuit in self.circuits():
            with self.subTest(circuit=circuit["nom"]):
                with self.assertRaises(ValidationError):
                    self.enregistrer(circuit, dette_id=-1)

                self.assertEqual(circuit["modele"].objects.count(), 0)

    # --------------------------------------------------
    # Annulation et historique
    # --------------------------------------------------
    def test_annulation_conserve_historique_et_retablit_solde(self):
        for circuit in self.circuits():
            with self.subTest(circuit=circuit["nom"]):
                dette = circuit["dette"]
                solde_initial = dette.solde
                mouvement = self.enregistrer(circuit)
                pk_initial = mouvement.pk

                date_avant = timezone.now()
                resultat = self.annuler(
                    circuit,
                    mouvement,
                    motif="  Erreur de saisie  ",
                )
                date_apres = timezone.now()

                mouvement.refresh_from_db()
                dette.refresh_from_db()

                self.assertEqual(resultat.pk, pk_initial)
                self.assertEqual(mouvement.pk, pk_initial)
                self.assertEqual(mouvement.montant, Decimal("10000"))
                self.assertEqual(
                    mouvement.statut,
                    StatutPaiement.ANNULE,
                )
                self.assertEqual(
                    mouvement.motif_annulation,
                    "Erreur de saisie",
                )
                self.assertIsNotNone(mouvement.annule_le)
                self.assertGreaterEqual(
                    mouvement.annule_le,
                    date_avant,
                )
                self.assertLessEqual(
                    mouvement.annule_le,
                    date_apres,
                )
                self.assertEqual(dette.solde, solde_initial)
                self.assertEqual(dette.total_paye, Decimal("0"))
                self.assertEqual(circuit["modele"].objects.count(), 1)

    def test_motif_invalide_refuse_sans_annulation(self):
        for circuit in self.circuits():
            mouvement = self.enregistrer(circuit)
            solde_avant = circuit["dette"].solde

            for motif in ("", "   ", None, 123):
                with self.subTest(
                    circuit=circuit["nom"],
                    motif=motif,
                ):
                    with self.assertRaises(ValidationError):
                        self.annuler(circuit, mouvement, motif=motif)

                    mouvement.refresh_from_db()
                    circuit["dette"].refresh_from_db()

                    self.assertEqual(
                        mouvement.statut,
                        StatutPaiement.VALIDE,
                    )
                    self.assertIsNone(mouvement.annule_le)
                    self.assertEqual(mouvement.motif_annulation, "")
                    self.assertEqual(
                        circuit["dette"].solde,
                        solde_avant,
                    )

    def test_double_annulation_refusee(self):
        for circuit in self.circuits():
            with self.subTest(circuit=circuit["nom"]):
                mouvement = self.enregistrer(circuit)
                self.annuler(
                    circuit,
                    mouvement,
                    motif="Premier motif",
                )
                mouvement.refresh_from_db()
                date_annulation = mouvement.annule_le

                with self.assertRaises(ValidationError):
                    self.annuler(
                        circuit,
                        mouvement,
                        motif="Deuxième motif",
                    )

                mouvement.refresh_from_db()

                self.assertEqual(
                    mouvement.statut,
                    StatutPaiement.ANNULE,
                )
                self.assertEqual(
                    mouvement.motif_annulation,
                    "Premier motif",
                )
                self.assertEqual(
                    mouvement.annule_le,
                    date_annulation,
                )
                self.assertEqual(circuit["modele"].objects.count(), 1)

    def test_annulation_mouvement_inexistant_refusee(self):
        for circuit in self.circuits():
            with self.subTest(circuit=circuit["nom"]):
                with self.assertRaises(ValidationError):
                    circuit["annuler"](
                        **{
                            "utilisateur": self.utilisateur,
                            circuit["cle_annulation"]: -1,
                            "motif": "Erreur de saisie",
                        }
                    )

                self.assertEqual(circuit["modele"].objects.count(), 0)

    # --------------------------------------------------
    # Séparation des circuits financiers
    # --------------------------------------------------
    def test_circuits_independants_apres_annulation(self):
        encaissement = enregistrer_encaissement(
            utilisateur=self.utilisateur,
            dette_id=self.dette_client.pk,
            montant="25000",
            date_paiement=self.date_test,
        )
        reglement = enregistrer_reglement_fournisseur(
            utilisateur=self.utilisateur,
            dette_id=self.dette_fournisseur.pk,
            montant="30000",
            date_paiement=self.date_test,
        )

        annuler_encaissement(
            utilisateur=self.utilisateur,
            paiement_id=encaissement.pk,
            motif="Erreur client",
        )

        self.dette_client.refresh_from_db()
        self.dette_fournisseur.refresh_from_db()
        reglement.refresh_from_db()

        self.assertEqual(self.dette_client.solde, Decimal("100000"))
        self.assertEqual(self.dette_fournisseur.solde, Decimal("50000"))
        self.assertEqual(reglement.statut, StatutPaiement.VALIDE)
        self.assertEqual(self.client_metier.total_recu, Decimal("0"))
        self.assertEqual(self.fournisseur.total_verse, Decimal("30000"))

        annuler_reglement_fournisseur(
            utilisateur=self.utilisateur,
            reglement_id=reglement.pk,
            motif="Erreur fournisseur",
        )

        self.dette_fournisseur.refresh_from_db()

        self.assertEqual(self.dette_fournisseur.solde, Decimal("80000"))
        self.assertEqual(self.fournisseur.total_verse, Decimal("0"))
        self.assertEqual(Paiement.objects.count(), 1)
        self.assertEqual(ReglementFournisseur.objects.count(), 1)

    # --------------------------------------------------
    # Isolation entre propriétaires
    # --------------------------------------------------
    def test_enregistrement_sur_dette_etrangere_refuse(self):
        for circuit in self.circuits():
            with self.subTest(circuit=circuit["nom"]):
                dette = circuit["autre_dette"]
                solde_initial = dette.solde

                # Refuse une dette appartenant à l'autre propriétaire.
                with self.assertRaises(ValidationError):
                    self.enregistrer(
                        circuit,
                        dette_id=dette.pk,
                    )

                dette.refresh_from_db()
                self.assertEqual(dette.solde, solde_initial)
                self.assertEqual(circuit["modele"].objects.count(), 0)

                # Le véritable propriétaire peut utiliser sa dette.
                mouvement = self.enregistrer(
                    circuit,
                    utilisateur=self.autre_utilisateur,
                    dette_id=dette.pk,
                )
                self.assertEqual(mouvement.dette_id, dette.pk)
                self.assertEqual(circuit["modele"].objects.count(), 1)

    def test_annulation_mouvement_etranger_refusee(self):
        for circuit in self.circuits():
            with self.subTest(circuit=circuit["nom"]):
                mouvement = self.enregistrer(
                    circuit,
                    utilisateur=self.autre_utilisateur,
                    dette_id=circuit["autre_dette"].pk,
                )
                solde_avant = circuit["autre_dette"].solde

                with self.assertRaises(ValidationError):
                    self.annuler(circuit, mouvement)

                mouvement.refresh_from_db()
                circuit["autre_dette"].refresh_from_db()

                self.assertEqual(
                    mouvement.statut,
                    StatutPaiement.VALIDE,
                )
                self.assertEqual(mouvement.motif_annulation, "")
                self.assertIsNone(mouvement.annule_le)
                self.assertEqual(
                    circuit["autre_dette"].solde,
                    solde_avant,
                )
                self.assertEqual(circuit["modele"].objects.count(), 1)

                # Le véritable propriétaire peut annuler.
                self.annuler(
                    circuit,
                    mouvement,
                    utilisateur=self.autre_utilisateur,
                )
                mouvement.refresh_from_db()
                self.assertEqual(
                    mouvement.statut,
                    StatutPaiement.ANNULE,
                )

    # --------------------------------------------------
    # Connexion et activation
    # --------------------------------------------------
    def test_utilisateur_anonyme_refuse(self):
        self.verifier_acces_refuse(AnonymousUser())

    def test_utilisateur_sans_profil_refuse(self):
        self.verifier_acces_refuse(self.utilisateur_sans_profil)

    def test_compte_desactive_refuse_meme_avec_objet_ancien(self):
        # Désactive en base sans rafraîchir l'objet reçu par le service.
        get_user_model().objects.filter(
            pk=self.utilisateur.pk,
        ).update(is_active=False)

        self.assertTrue(self.utilisateur.is_active)
        self.verifier_acces_refuse(self.utilisateur)

    def test_espace_desactive_refuse_meme_avec_profil_en_cache(self):
        profil_en_cache = self.utilisateur.profil_proprietaire
        self.assertTrue(profil_en_cache.actif)

        Proprietaire.objects.filter(
            pk=self.proprietaire.pk,
        ).update(actif=False)

        self.assertTrue(profil_en_cache.actif)
        self.verifier_acces_refuse(self.utilisateur)

    def test_administrateur_sans_profil_refuse(self):
        self.assertTrue(self.administrateur.is_staff)
        self.assertTrue(self.administrateur.is_superuser)
        self.verifier_acces_refuse(self.administrateur)

    def test_argument_utilisateur_obligatoire(self):
        for circuit in self.circuits():
            with self.subTest(circuit=circuit["nom"]):
                # L'argument utilisateur est absent volontairement.
                with self.assertRaises(TypeError):
                    circuit["enregistrer"](
                        dette_id=circuit["dette"].pk,
                        montant="10000",
                    )

                mouvement = self.enregistrer(circuit)

                with self.assertRaises(TypeError):
                    circuit["annuler"](
                        **{
                            circuit["cle_annulation"]: mouvement.pk,
                            "motif": "Erreur de saisie",
                        }
                    )

                mouvement.refresh_from_db()

                self.assertEqual(
                    mouvement.statut,
                    StatutPaiement.VALIDE,
                )
                self.assertIsNone(mouvement.annule_le)
                self.assertEqual(
                    circuit["modele"].objects.count(),
                    1,
                )