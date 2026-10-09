from datetime import date
from decimal import Decimal

from django.test import SimpleTestCase
from django.utils import timezone

from credit.forms import (
    AnnulationMouvementForm,
    EncaissementForm,
    ReglementFournisseurForm,
)
from credit.models import ModePaiement


class FormulairesFinanciersTests(SimpleTestCase):
    """Vérifie la saisie des mouvements et des annulations."""

    formulaires_mouvement = (
        EncaissementForm,
        ReglementFournisseurForm,
    )

    def donnees_valides(self, **modifications):
        donnees = {
            "montant": "25000",
            "date_paiement": "2026-10-06",
            "mode_paiement": ModePaiement.ESPECES,
            "reference": "REF-TEST",
            "note_interne": "Versement de test",
        }
        donnees.update(modifications)
        return donnees

    # --------------------------------------------------
    # Données valides
    # --------------------------------------------------
    def test_mouvement_valide(self):
        for formulaire in self.formulaires_mouvement:
            with self.subTest(formulaire=formulaire.__name__):
                form = formulaire(data=self.donnees_valides())

                self.assertTrue(form.is_valid(), form.errors.as_json())
                self.assertEqual(
                    form.cleaned_data["montant"],
                    Decimal("25000"),
                )
                self.assertEqual(
                    form.cleaned_data["date_paiement"],
                    date(2026, 10, 6),
                )
                self.assertEqual(
                    form.cleaned_data["mode_paiement"],
                    ModePaiement.ESPECES,
                )
                self.assertEqual(
                    form.cleaned_data["reference"],
                    "REF-TEST",
                )
                self.assertEqual(
                    form.cleaned_data["note_interne"],
                    "Versement de test",
                )

    def test_reference_et_note_facultatives(self):
        donnees = self.donnees_valides()
        donnees.pop("reference")
        donnees.pop("note_interne")

        for formulaire in self.formulaires_mouvement:
            with self.subTest(formulaire=formulaire.__name__):
                form = formulaire(data=donnees)

                self.assertTrue(form.is_valid(), form.errors.as_json())
                self.assertEqual(form.cleaned_data["reference"], "")
                self.assertEqual(form.cleaned_data["note_interne"], "")

    def test_date_format_francais_acceptee(self):
        for formulaire in self.formulaires_mouvement:
            with self.subTest(formulaire=formulaire.__name__):
                form = formulaire(
                    data=self.donnees_valides(
                        date_paiement="06/10/2026",
                    ),
                )

                self.assertTrue(form.is_valid(), form.errors.as_json())
                self.assertEqual(
                    form.cleaned_data["date_paiement"],
                    date(2026, 10, 6),
                )

    def test_date_initiale_et_mode_initial(self):
        for formulaire in self.formulaires_mouvement:
            with self.subTest(formulaire=formulaire.__name__):
                date_avant = timezone.localdate()
                form = formulaire()
                date_initiale = form["date_paiement"].initial
                date_apres = timezone.localdate()

                self.assertIn(
                    date_initiale,
                    (date_avant, date_apres),
                )
                self.assertEqual(
                    form["mode_paiement"].initial,
                    ModePaiement.ESPECES,
                )
                self.assertFalse(form.is_bound)

    # --------------------------------------------------
    # Données invalides
    # --------------------------------------------------
    def test_montants_invalides_refuses(self):
        montants = (
            "",
            "0",
            "-1",
            "1000.50",
            "abc",
            "NaN",
            "Infinity",
            "100000000000000",
        )

        for formulaire in self.formulaires_mouvement:
            for montant in montants:
                with self.subTest(
                    formulaire=formulaire.__name__,
                    montant=montant,
                ):
                    form = formulaire(
                        data=self.donnees_valides(montant=montant),
                    )

                    self.assertFalse(form.is_valid())
                    self.assertIn("montant", form.errors)

    def test_dates_invalides_refusees(self):
        for formulaire in self.formulaires_mouvement:
            for valeur in ("", "abc", "2026-02-30"):
                with self.subTest(
                    formulaire=formulaire.__name__,
                    date_paiement=valeur,
                ):
                    form = formulaire(
                        data=self.donnees_valides(
                            date_paiement=valeur,
                        ),
                    )

                    self.assertFalse(form.is_valid())
                    self.assertIn("date_paiement", form.errors)

    def test_modes_invalides_refuses(self):
        for formulaire in self.formulaires_mouvement:
            for valeur in ("", "inconnu"):
                with self.subTest(
                    formulaire=formulaire.__name__,
                    mode_paiement=valeur,
                ):
                    form = formulaire(
                        data=self.donnees_valides(
                            mode_paiement=valeur,
                        ),
                    )

                    self.assertFalse(form.is_valid())
                    self.assertIn("mode_paiement", form.errors)

    def test_reference_trop_longue_refusee(self):
        for formulaire in self.formulaires_mouvement:
            with self.subTest(formulaire=formulaire.__name__):
                limite = formulaire().fields["reference"].max_length

                if limite is None:
                    # Aucune limite de longueur définie par le modèle.
                    continue

                form = formulaire(
                    data=self.donnees_valides(
                        reference="R" * (limite + 1),
                    ),
                )

                self.assertFalse(form.is_valid())
                self.assertIn("reference", form.errors)

    # --------------------------------------------------
    # Annulation
    # --------------------------------------------------
    def test_motif_valide_et_espaces_retires(self):
        form = AnnulationMouvementForm(
            data={
                "motif_annulation": "  Erreur de saisie  ",
            },
        )

        self.assertTrue(form.is_valid(), form.errors.as_json())
        self.assertEqual(
            form.cleaned_data["motif_annulation"],
            "Erreur de saisie",
        )

    def test_motif_vide_refuse(self):
        for motif in ("", "   ", None):
            with self.subTest(motif=motif):
                form = AnnulationMouvementForm(
                    data={"motif_annulation": motif},
                )

                self.assertFalse(form.is_valid())
                self.assertIn("motif_annulation", form.errors)

    def test_motif_absent_refuse(self):
        form = AnnulationMouvementForm(data={})

        self.assertFalse(form.is_valid())
        self.assertIn("motif_annulation", form.errors)