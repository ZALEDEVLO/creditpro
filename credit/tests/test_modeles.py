from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase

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


class ModelesFinanciersTests(TestCase):
    """Vérifie les deux circuits financiers de CréditPro."""

    @classmethod
    def setUpTestData(cls):
        cls.date_test = date(2026, 10, 6)

        utilisateur = get_user_model().objects.create_user(
            username="proprietaire_test",
            password="MotDePasse-Test-2026!",
        )

        cls.proprietaire = Proprietaire.objects.create(
            utilisateur=utilisateur,
            nom="Propriétaire de test",
            telephone="770000000",
            nom_activite="Activité de test",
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

    def encaisser(self, montant, statut=StatutPaiement.VALIDE):
        return Paiement.objects.create(
            dette=self.dette_client,
            montant=Decimal(montant),
            date_paiement=self.date_test,
            mode_paiement=ModePaiement.ESPECES,
            statut=statut,
        )

    def regler(self, montant, statut=StatutPaiement.VALIDE):
        return ReglementFournisseur.objects.create(
            dette=self.dette_fournisseur,
            montant=Decimal(montant),
            date_paiement=self.date_test,
            mode_paiement=ModePaiement.ESPECES,
            statut=statut,
        )

    # --------------------------------------------------
    # Calculs clients
    # --------------------------------------------------
    def test_client_sans_dette(self):
        personne = Client.objects.create(
            proprietaire=self.proprietaire,
            nom="Moussa Fall",
            telephone="772345678",
        )

        self.assertEqual(personne.total_dettes, Decimal("0"))
        self.assertEqual(personne.total_recu, Decimal("0"))
        self.assertEqual(personne.reste_a_recevoir, Decimal("0"))

    def test_dette_client_sans_paiement(self):
        self.assertEqual(self.dette_client.total_paye, Decimal("0"))
        self.assertEqual(self.dette_client.solde, Decimal("100000"))
        self.assertFalse(self.dette_client.est_soldee)

    def test_encaissement_partiel(self):
        self.encaisser("25000")

        self.assertEqual(self.dette_client.total_paye, Decimal("25000"))
        self.assertEqual(self.dette_client.solde, Decimal("75000"))
        self.assertEqual(self.client_metier.total_recu, Decimal("25000"))
        self.assertEqual(
            self.client_metier.reste_a_recevoir,
            Decimal("75000"),
        )

    def test_encaissement_integral(self):
        self.encaisser("100000")

        self.assertEqual(self.dette_client.solde, Decimal("0"))
        self.assertTrue(self.dette_client.est_soldee)
        self.assertEqual(
            self.client_metier.reste_a_recevoir,
            Decimal("0"),
        )

    def test_encaissement_annule_exclu_des_totaux(self):
        self.encaisser("25000")
        self.encaisser("10000", StatutPaiement.ANNULE)

        self.assertEqual(self.dette_client.total_paye, Decimal("25000"))
        self.assertEqual(self.dette_client.solde, Decimal("75000"))
        self.assertEqual(self.client_metier.total_recu, Decimal("25000"))
        self.assertEqual(self.dette_client.mouvements.count(), 2)

    def test_client_avec_plusieurs_dettes(self):
        autre_dette = Dette.objects.create(
            client=self.client_metier,
            montant=Decimal("50000"),
            date=self.date_test,
        )
        self.encaisser("25000")
        Paiement.objects.create(
            dette=autre_dette,
            montant=Decimal("10000"),
            date_paiement=self.date_test,
        )

        self.assertEqual(
            self.client_metier.total_dettes,
            Decimal("150000"),
        )
        self.assertEqual(self.client_metier.total_recu, Decimal("35000"))
        self.assertEqual(
            self.client_metier.reste_a_recevoir,
            Decimal("115000"),
        )

    # --------------------------------------------------
    # Calculs fournisseurs
    # --------------------------------------------------
    def test_fournisseur_sans_dette(self):
        personne = Fournisseur.objects.create(
            proprietaire=self.proprietaire,
            nom="Maison Sow",
            telephone="763334455",
        )

        self.assertEqual(personne.total_dettes, Decimal("0"))
        self.assertEqual(personne.total_verse, Decimal("0"))
        self.assertEqual(personne.reste_a_payer, Decimal("0"))

    def test_dette_fournisseur_sans_reglement(self):
        self.assertEqual(
            self.dette_fournisseur.total_paye,
            Decimal("0"),
        )
        self.assertEqual(self.dette_fournisseur.solde, Decimal("80000"))
        self.assertFalse(self.dette_fournisseur.est_soldee)

    def test_reglement_partiel(self):
        self.regler("30000")

        self.assertEqual(
            self.dette_fournisseur.total_paye,
            Decimal("30000"),
        )
        self.assertEqual(self.dette_fournisseur.solde, Decimal("50000"))
        self.assertEqual(self.fournisseur.total_verse, Decimal("30000"))
        self.assertEqual(self.fournisseur.reste_a_payer, Decimal("50000"))

    def test_reglement_integral(self):
        self.regler("80000")

        self.assertEqual(self.dette_fournisseur.solde, Decimal("0"))
        self.assertTrue(self.dette_fournisseur.est_soldee)
        self.assertEqual(self.fournisseur.reste_a_payer, Decimal("0"))

    def test_reglement_annule_exclu_des_totaux(self):
        self.regler("30000")
        self.regler("10000", StatutPaiement.ANNULE)

        self.assertEqual(
            self.dette_fournisseur.total_paye,
            Decimal("30000"),
        )
        self.assertEqual(self.dette_fournisseur.solde, Decimal("50000"))
        self.assertEqual(self.fournisseur.total_verse, Decimal("30000"))
        self.assertEqual(self.dette_fournisseur.mouvements.count(), 2)

    def test_fournisseur_avec_plusieurs_dettes(self):
        autre_dette = DetteFournisseur.objects.create(
            fournisseur=self.fournisseur,
            montant=Decimal("20000"),
            date=self.date_test,
        )
        self.regler("30000")
        ReglementFournisseur.objects.create(
            dette=autre_dette,
            montant=Decimal("5000"),
            date_paiement=self.date_test,
        )

        self.assertEqual(
            self.fournisseur.total_dettes,
            Decimal("100000"),
        )
        self.assertEqual(self.fournisseur.total_verse, Decimal("35000"))
        self.assertEqual(self.fournisseur.reste_a_payer, Decimal("65000"))

    # --------------------------------------------------
    # Séparation des circuits et références
    # --------------------------------------------------
    def test_circuits_clients_et_fournisseurs_separes(self):
        self.encaisser("25000")
        self.regler("30000")

        self.assertEqual(self.client_metier.total_recu, Decimal("25000"))
        self.assertEqual(self.fournisseur.total_verse, Decimal("30000"))
        self.assertEqual(self.dette_client.solde, Decimal("75000"))
        self.assertEqual(self.dette_fournisseur.solde, Decimal("50000"))

    def test_numeros_des_documents(self):
        paiement = self.encaisser("25000")
        reglement = self.regler("30000")

        self.assertEqual(
            self.dette_client.numero,
            f"DET-{self.dette_client.pk:06d}",
        )
        self.assertEqual(
            self.dette_fournisseur.numero,
            f"DF-{self.dette_fournisseur.pk:06d}",
        )
        self.assertEqual(paiement.numero, f"PAY-{paiement.pk:06d}")
        self.assertEqual(reglement.numero, f"REG-{reglement.pk:06d}")

    # --------------------------------------------------
    # Protections de suppression
    # --------------------------------------------------
    def test_client_ayant_dette_protege(self):
        with self.assertRaises(ProtectedError):
            self.client_metier.delete()

        self.assertTrue(
            Client.objects.filter(pk=self.client_metier.pk).exists()
        )

    def test_fournisseur_ayant_dette_protege(self):
        with self.assertRaises(ProtectedError):
            self.fournisseur.delete()

        self.assertTrue(
            Fournisseur.objects.filter(pk=self.fournisseur.pk).exists()
        )

    def test_dette_client_ayant_paiement_annule_protegee(self):
        self.encaisser("25000", StatutPaiement.ANNULE)

        with self.assertRaises(ProtectedError):
            self.dette_client.delete()

        self.assertEqual(Paiement.objects.count(), 1)

    def test_dette_fournisseur_ayant_reglement_annule_protegee(self):
        self.regler("30000", StatutPaiement.ANNULE)

        with self.assertRaises(ProtectedError):
            self.dette_fournisseur.delete()

        self.assertEqual(ReglementFournisseur.objects.count(), 1)

    def test_desactivation_conserve_historique(self):
        self.encaisser("25000")
        self.regler("30000")

        for personne in (self.client_metier, self.fournisseur):
            personne.actif = False
            personne.save(update_fields=["actif"])
            personne.refresh_from_db()
            self.assertFalse(personne.actif)

        self.assertEqual(self.client_metier.dettes.count(), 1)
        self.assertEqual(self.fournisseur.dettes.count(), 1)
        self.assertEqual(Paiement.objects.count(), 1)
        self.assertEqual(ReglementFournisseur.objects.count(), 1)

    # --------------------------------------------------
    # Contraintes au niveau de la base
    # --------------------------------------------------
    def test_montants_non_positifs_refuses(self):
        cas = (
            (Dette, {"client": self.client_metier}),
            (
                DetteFournisseur,
                {"fournisseur": self.fournisseur},
            ),
            (Paiement, {"dette": self.dette_client}),
            (
                ReglementFournisseur,
                {"dette": self.dette_fournisseur},
            ),
        )

        for modele, relations in cas:
            for montant in ("0", "-1"):
                with self.subTest(
                    modele=modele.__name__,
                    montant=montant,
                ):
                    with self.assertRaises(IntegrityError):
                        with transaction.atomic():
                            modele.objects.create(
                                montant=Decimal(montant),
                                **relations,
                            )

    def test_statuts_invalides_refuses(self):
        cas = (
            (Paiement, self.dette_client),
            (ReglementFournisseur, self.dette_fournisseur),
        )

        for modele, dette in cas:
            with self.subTest(modele=modele.__name__):
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        modele.objects.create(
                            dette=dette,
                            montant=Decimal("1000"),
                            statut="inconnu",
                        )

    def test_modes_invalides_refuses(self):
        cas = (
            (Paiement, self.dette_client),
            (ReglementFournisseur, self.dette_fournisseur),
        )

        for modele, dette in cas:
            with self.subTest(modele=modele.__name__):
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        modele.objects.create(
                            dette=dette,
                            montant=Decimal("1000"),
                            mode_paiement="inconnu",
                        )