from django import forms
from django.test import TestCase

from credit.administration_parametres_forms import (
    ParametresAbonnementsAdministrationForm,
)
from credit.models import (
    ParametresAbonnement,
    RegleExpirationAbonnement,
)


# ==================================================
# TESTS DU FORMULAIRE DES PARAMÈTRES D'ABONNEMENT
# ==================================================
class ParametresAbonnementsFormTests(TestCase):
    def setUp(self):
        self.parametres, _ = (
            ParametresAbonnement.objects.update_or_create(
                pk=1,
                defaults={
                    "essai_active": True,
                    "duree_essai_jours": 30,
                    "regle_expiration": (
                        RegleExpirationAbonnement.DELAI_GRACE
                    ),
                    "duree_grace_jours": 3,
                    "seuil_expiration_jours": 7,
                    "renouvellement_anticipe_autorise": True,
                },
            )
        )

    def _donnees(self, **modifications):
        donnees = {
            "essai_active": "on",
            "duree_essai_jours": "30",
            "regle_expiration": (
                RegleExpirationAbonnement.DELAI_GRACE
            ),
            "duree_grace_jours": "3",
            "seuil_expiration_jours": "7",
        }

        donnees.update(modifications)
        return donnees

    def _formulaire(self, donnees):
        return ParametresAbonnementsAdministrationForm(
            data=donnees,
            instance=self.parametres,
        )

    def test_formulaire_valide(self):
        form = self._formulaire(self._donnees())

        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(
            form.cleaned_data["duree_essai_jours"],
            30,
        )
        self.assertEqual(
            form.cleaned_data["duree_grace_jours"],
            3,
        )
        self.assertEqual(
            form.cleaned_data["seuil_expiration_jours"],
            7,
        )

    def test_boutons_radio_affichent_les_deux_regles(self):
        form = ParametresAbonnementsAdministrationForm(
            instance=self.parametres,
        )

        champ = form.fields["regle_expiration"]
        rendu = str(form["regle_expiration"])

        self.assertIsInstance(
            champ.widget,
            forms.RadioSelect,
        )
        self.assertEqual(
            list(champ.widget.choices),
            list(champ.choices),
        )

        self.assertIn('type="radio"', rendu)
        self.assertIn('value="lecture_seule"', rendu)
        self.assertIn('value="delai_grace"', rendu)

    def test_regle_enregistree_selectionnee(self):
        form = ParametresAbonnementsAdministrationForm(
            instance=self.parametres,
        )

        groupes = form.fields[
            "regle_expiration"
        ].widget.optgroups(
            "regle_expiration",
            [self.parametres.regle_expiration],
        )

        options_selectionnees = [
            option["value"]
            for _, options, _ in groupes
            for option in options
            if option["selected"]
        ]

        self.assertEqual(
            options_selectionnees,
            [RegleExpirationAbonnement.DELAI_GRACE],
        )

    def test_regle_absente_refusee(self):
        donnees = self._donnees()
        donnees.pop("regle_expiration")

        form = self._formulaire(donnees)

        self.assertFalse(form.is_valid())
        self.assertIn(
            "regle_expiration",
            form.errors,
        )

    def test_regle_inconnue_refusee(self):
        form = self._formulaire(
            self._donnees(
                regle_expiration="regle_inconnue",
            ),
        )

        self.assertFalse(form.is_valid())
        self.assertIn(
            "regle_expiration",
            form.errors,
        )

    def test_durees_et_seuil_invalides_refuses(self):
        valeurs_invalides = {
            "duree_essai_jours": (
                "",
                "0",
                "-1",
                "366",
                "1.5",
                "abc",
            ),
            "duree_grace_jours": (
                "",
                "0",
                "-1",
                "31",
                "1.5",
                "abc",
            ),
            "seuil_expiration_jours": (
                "",
                "0",
                "-1",
                "31",
                "1.5",
                "abc",
            ),
        }

        for nom_champ, valeurs in valeurs_invalides.items():
            for valeur in valeurs:
                with self.subTest(
                    champ=nom_champ,
                    valeur=valeur,
                ):
                    self.parametres.refresh_from_db()

                    form = self._formulaire(
                        self._donnees(
                            **{nom_champ: valeur},
                        ),
                    )

                    self.assertFalse(form.is_valid())
                    self.assertIn(
                        nom_champ,
                        form.errors,
                    )

    def test_valeurs_limites_acceptees(self):
        for essai, grace, seuil in (
            (1, 1, 1),
            (365, 30, 30),
        ):
            with self.subTest(
                essai=essai,
                grace=grace,
                seuil=seuil,
            ):
                self.parametres.refresh_from_db()

                form = self._formulaire(
                    self._donnees(
                        duree_essai_jours=str(essai),
                        duree_grace_jours=str(grace),
                        seuil_expiration_jours=str(seuil),
                    ),
                )

                self.assertTrue(
                    form.is_valid(),
                    form.errors,
                )

    def test_case_essai_absente_desactive_lessai(self):
        donnees = self._donnees()
        donnees.pop("essai_active")

        form = self._formulaire(donnees)

        self.assertTrue(form.is_valid(), form.errors)
        self.assertFalse(
            form.cleaned_data["essai_active"],
        )

    def test_enregistrement_conserve_les_champs_exclus(self):
        auteur_initial = self.parametres.modifie_par_id

        donnees = self._donnees(
            duree_essai_jours="14",
            regle_expiration=(
                RegleExpirationAbonnement.LECTURE_SEULE
            ),
            duree_grace_jours="5",
            seuil_expiration_jours="4",
            renouvellement_anticipe_autorise="",
            modifie_par="999999",
            id="2",
        )

        form = self._formulaire(donnees)

        self.assertTrue(form.is_valid(), form.errors)

        form.save()
        self.parametres.refresh_from_db()

        self.assertEqual(self.parametres.pk, 1)
        self.assertEqual(
            self.parametres.duree_essai_jours,
            14,
        )
        self.assertEqual(
            self.parametres.duree_grace_jours,
            5,
        )
        self.assertEqual(
            self.parametres.seuil_expiration_jours,
            4,
        )
        self.assertEqual(
            self.parametres.duree_grace_effective_jours,
            0,
        )
        self.assertTrue(
            self.parametres.renouvellement_anticipe_autorise,
        )
        self.assertEqual(
            self.parametres.modifie_par_id,
            auteur_initial,
        )

        for nom_champ in (
            "id",
            "modifie_par",
            "renouvellement_anticipe_autorise",
        ):
            self.assertNotIn(
                nom_champ,
                form.fields,
            )

    def test_validation_invalide_necrit_pas_en_base(self):
        form = self._formulaire(
            self._donnees(
                duree_essai_jours="14",
                seuil_expiration_jours="0",
            ),
        )

        self.assertFalse(form.is_valid())

        self.parametres.refresh_from_db()

        self.assertEqual(
            self.parametres.duree_essai_jours,
            30,
        )
        self.assertEqual(
            self.parametres.seuil_expiration_jours,
            7,
        )

    def test_formulaire_identique_sans_changement(self):
        form = self._formulaire(self._donnees())

        self.assertTrue(form.is_valid(), form.errors)
        self.assertFalse(form.has_changed())