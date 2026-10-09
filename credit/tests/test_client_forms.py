from django.contrib.auth import get_user_model
from django.test import TestCase

from credit.client_forms import ClientForm
from credit.models import Client, Proprietaire


class FormulaireClientTests(TestCase):
    """Vérifie la saisie des clients et les champs non éditables."""

    @classmethod
    def setUpTestData(cls):
        User = get_user_model()

        cls.utilisateur = User.objects.create_user(
            username="proprietaire_client_test",
            password="Client-Test-2026!",
        )
        cls.proprietaire = Proprietaire.objects.create(
            utilisateur=cls.utilisateur,
            nom="Propriétaire principal",
        )

        autre_utilisateur = User.objects.create_user(
            username="autre_proprietaire_client_test",
            password="Autre-Client-Test-2026!",
        )
        cls.autre_proprietaire = Proprietaire.objects.create(
            utilisateur=autre_utilisateur,
            nom="Autre propriétaire",
        )

        cls.client_metier = Client.objects.create(
            proprietaire=cls.proprietaire,
            nom="Awa Diop",
            telephone="771234567",
            adresse="Dakar",
            note_interne="Fiche initiale",
        )

    def donnees_valides(self, **modifications):
        donnees = {
            "nom": "Moussa Fall",
            "telephone": "772345678",
            "adresse": "Thiès",
            "note_interne": "Nouveau client",
        }
        donnees.update(modifications)
        return donnees

    # --------------------------------------------------
    # Structure et saisie
    # --------------------------------------------------
    def test_champs_editables_limites(self):
        form = ClientForm()

        self.assertEqual(
            list(form.fields),
            ["nom", "telephone", "adresse", "note_interne"],
        )
        self.assertNotIn("proprietaire", form.fields)
        self.assertNotIn("actif", form.fields)
        self.assertNotIn("cree_le", form.fields)
        self.assertNotIn("modifie_le", form.fields)

    def test_donnees_valides(self):
        form = ClientForm(data=self.donnees_valides())

        self.assertTrue(form.is_valid(), form.errors.as_json())
        self.assertEqual(form.cleaned_data["nom"], "Moussa Fall")
        self.assertEqual(
            form.cleaned_data["telephone"],
            "772345678",
        )
        self.assertEqual(form.cleaned_data["adresse"], "Thiès")
        self.assertEqual(
            form.cleaned_data["note_interne"],
            "Nouveau client",
        )

        # Valider le formulaire ne doit pas créer de fiche.
        self.assertEqual(Client.objects.count(), 1)

    def test_nom_et_telephone_obligatoires(self):
        for champ in ("nom", "telephone"):
            for valeur in ("", "   ", None):
                with self.subTest(champ=champ, valeur=valeur):
                    form = ClientForm(
                        data=self.donnees_valides(
                            **{champ: valeur},
                        ),
                    )

                    self.assertFalse(form.is_valid())
                    self.assertIn(champ, form.errors)

        self.assertEqual(Client.objects.count(), 1)

    def test_adresse_et_note_facultatives(self):
        donnees = self.donnees_valides()
        donnees.pop("adresse")
        donnees.pop("note_interne")

        form = ClientForm(data=donnees)

        self.assertTrue(form.is_valid(), form.errors.as_json())
        self.assertEqual(form.cleaned_data["adresse"], "")
        self.assertEqual(form.cleaned_data["note_interne"], "")

    def test_longueurs_maximales_respectees(self):
        limites = {
            "nom": 150,
            "telephone": 30,
            "adresse": 255,
        }

        for champ, limite in limites.items():
            with self.subTest(champ=champ):
                form_valide = ClientForm(
                    data=self.donnees_valides(
                        **{champ: "X" * limite},
                    ),
                )
                self.assertTrue(
                    form_valide.is_valid(),
                    form_valide.errors.as_json(),
                )

                form_invalide = ClientForm(
                    data=self.donnees_valides(
                        **{champ: "X" * (limite + 1)},
                    ),
                )
                self.assertFalse(form_invalide.is_valid())
                self.assertIn(champ, form_invalide.errors)

    def test_espaces_peripheriques_retires(self):
        form = ClientForm(
            data=self.donnees_valides(
                nom="  Moussa Fall  ",
                telephone="  +221 772345678  ",
                adresse="  Thiès  ",
                note_interne="  Note de test  ",
            ),
        )

        self.assertTrue(form.is_valid(), form.errors.as_json())
        self.assertEqual(form.cleaned_data["nom"], "Moussa Fall")
        self.assertEqual(
            form.cleaned_data["telephone"],
            "+221 772345678",
        )
        self.assertEqual(form.cleaned_data["adresse"], "Thiès")
        self.assertEqual(
            form.cleaned_data["note_interne"],
            "Note de test",
        )

    # --------------------------------------------------
    # Création et protection des champs
    # --------------------------------------------------
    def test_creation_avec_proprietaire_attribue_cote_serveur(self):
        form = ClientForm(
            data=self.donnees_valides(
                proprietaire=str(self.autre_proprietaire.pk),
            ),
        )

        self.assertTrue(form.is_valid(), form.errors.as_json())

        client_metier = form.save(commit=False)

        self.assertIsNone(client_metier.pk)
        self.assertIsNone(client_metier.proprietaire_id)
        self.assertEqual(Client.objects.count(), 1)

        # Simule l'attribution par la future vue.
        client_metier.proprietaire = self.proprietaire
        client_metier.full_clean()
        client_metier.save()
        client_metier.refresh_from_db()

        self.assertEqual(
            client_metier.proprietaire_id,
            self.proprietaire.pk,
        )
        self.assertEqual(client_metier.nom, "Moussa Fall")
        self.assertTrue(client_metier.actif)
        self.assertEqual(Client.objects.count(), 2)

    def test_modification_ne_change_pas_proprietaire(self):
        form = ClientForm(
            data=self.donnees_valides(
                proprietaire=str(self.autre_proprietaire.pk),
            ),
            instance=self.client_metier,
        )

        self.assertTrue(form.is_valid(), form.errors.as_json())

        client_metier = form.save()
        client_metier.refresh_from_db()

        self.assertEqual(client_metier.pk, self.client_metier.pk)
        self.assertEqual(
            client_metier.proprietaire_id,
            self.proprietaire.pk,
        )
        self.assertEqual(client_metier.nom, "Moussa Fall")
        self.assertEqual(client_metier.telephone, "772345678")
        self.assertEqual(Client.objects.count(), 1)

    def test_modification_ne_reactive_pas_fiche(self):
        self.client_metier.actif = False
        self.client_metier.save(update_fields=["actif"])

        form = ClientForm(
            data=self.donnees_valides(
                actif="on",
            ),
            instance=self.client_metier,
        )

        self.assertTrue(form.is_valid(), form.errors.as_json())

        client_metier = form.save()
        client_metier.refresh_from_db()

        self.assertFalse(client_metier.actif)
        self.assertEqual(
            client_metier.proprietaire_id,
            self.proprietaire.pk,
        )