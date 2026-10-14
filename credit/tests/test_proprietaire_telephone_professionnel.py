from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from credit.models import Proprietaire
from credit.proprietaire_forms import (
    EntrepriseProprietaireForm,
    ProfilProprietaireForm,
)
from credit.views import PREUVE_CONNEXION


@override_settings(USE_TZ=True, TIME_ZONE="Africa/Dakar")
class ProprietaireTelephoneProfessionnelTests(TestCase):
    def setUp(self):
        self.utilisateur = get_user_model().objects.create_user(
            username="telephone_professionnel_test",
            password=None,
        )

        self.proprietaire = Proprietaire.objects.create(
            utilisateur=self.utilisateur,
            nom="Propriétaire téléphone",
            email="telephone-pro-test@example.com",
            email_verifie_le=timezone.now() - timedelta(days=1),
            telephone="+221 77 000 00 00",
            nom_activite="Entreprise téléphone",
            adresse="Adresse de test",
            email_professionnel="contact-entreprise@example.com",
            telephone_professionnel="+221 33 000 00 00",
            secteur_activite="Commerce",
            description_activite="Description de test.",
            actif=True,
        )

        self.url_entreprise = reverse(
            "credit:proprietaire_entreprise",
        )

        self.url_profil = reverse(
            "credit:proprietaire_profil",
        )

        self.url_accueil = reverse(
            "credit:proprietaire_accueil",
        )

        self.client.force_login(self.utilisateur)

        session = self.client.session
        session[PREUVE_CONNEXION] = {
            "utilisateur_id": str(self.utilisateur.pk),
            "email": self.proprietaire.email,
            "email_verifie_le": (
                self.proprietaire.email_verifie_le.isoformat()
            ),
        }
        session.save()

    def _donnees_entreprise(self, **modifications):
        donnees = {
            "nom_activite": self.proprietaire.nom_activite,
            "adresse": self.proprietaire.adresse,
            "email_professionnel": (
                self.proprietaire.email_professionnel
            ),
            "telephone_professionnel": (
                self.proprietaire.telephone_professionnel
            ),
            "secteur_activite": self.proprietaire.secteur_activite,
            "description_activite": (
                self.proprietaire.description_activite
            ),
        }

        donnees.update(modifications)
        return donnees

    def _etat_proprietaire(self, proprietaire=None):
        proprietaire = proprietaire or self.proprietaire

        return (
            Proprietaire.objects
            .filter(pk=proprietaire.pk)
            .values()
            .get()
        )

    def test_champs_personnels_et_professionnels_separes(self):
        formulaire_profil = ProfilProprietaireForm(
            instance=self.proprietaire,
        )

        formulaire_entreprise = EntrepriseProprietaireForm(
            instance=self.proprietaire,
        )

        self.assertIn(
            "telephone",
            formulaire_profil.fields,
        )
        self.assertNotIn(
            "telephone_professionnel",
            formulaire_profil.fields,
        )

        self.assertIn(
            "telephone_professionnel",
            formulaire_entreprise.fields,
        )
        self.assertNotIn(
            "telephone",
            formulaire_entreprise.fields,
        )

        self.assertFalse(
            formulaire_entreprise.fields[
                "telephone_professionnel"
            ].required,
        )

    def test_formulaire_affiche_telephone_professionnel(self):
        response = self.client.get(self.url_entreprise)

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            'name="telephone_professionnel"',
        )
        self.assertContains(
            response,
            self.proprietaire.telephone_professionnel,
        )

    def test_enregistrement_normalise_sans_modifier_autres_champs(self):
        avant = self._etat_proprietaire()

        response = self.client.post(
            self.url_entreprise,
            self._donnees_entreprise(
                telephone_professionnel="  +221 33 123 45 67  ",
            ),
        )

        self.assertRedirects(
            response,
            self.url_entreprise,
            fetch_redirect_response=False,
        )

        apres = self._etat_proprietaire()

        self.assertEqual(
            apres["telephone_professionnel"],
            "+221 33 123 45 67",
        )

        for champ, valeur in avant.items():
            if champ not in {
                "telephone_professionnel",
                "modifie_le",
            }:
                with self.subTest(champ=champ):
                    self.assertEqual(
                        apres[champ],
                        valeur,
                    )

        self.assertFalse(
            self.proprietaire.abonnements.exists(),
        )

    def test_telephone_professionnel_peut_etre_efface(self):
        telephone_personnel = self.proprietaire.telephone

        response = self.client.post(
            self.url_entreprise,
            self._donnees_entreprise(
                telephone_professionnel="",
            ),
        )

        self.assertRedirects(
            response,
            self.url_entreprise,
            fetch_redirect_response=False,
        )

        self.proprietaire.refresh_from_db()

        self.assertEqual(
            self.proprietaire.telephone_professionnel,
            "",
        )
        self.assertEqual(
            self.proprietaire.telephone,
            telephone_personnel,
        )

    def test_telephone_trop_long_refuse_sans_mutation(self):
        avant = self._etat_proprietaire()

        response = self.client.post(
            self.url_entreprise,
            self._donnees_entreprise(
                telephone_professionnel="1" * 31,
            ),
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "telephone_professionnel",
            response.context["form"].errors,
        )
        self.assertContains(
            response,
            "Le téléphone professionnel ne doit pas dépasser "
            "30 caractères.",
        )

        self.assertEqual(
            self._etat_proprietaire(),
            avant,
        )

    def test_identifiant_etranger_ne_modifie_pas_autre_proprietaire(self):
        autre_utilisateur = get_user_model().objects.create_user(
            username="autre_telephone_professionnel_test",
            password=None,
        )

        autre = Proprietaire.objects.create(
            utilisateur=autre_utilisateur,
            nom="Autre propriétaire",
            email="autre-telephone-pro@example.com",
            email_verifie_le=timezone.now() - timedelta(days=1),
            telephone="+221 78 000 00 00",
            telephone_professionnel="+221 33 999 99 99",
            actif=True,
        )

        avant_autre = self._etat_proprietaire(autre)

        response = self.client.post(
            self.url_entreprise,
            self._donnees_entreprise(
                telephone_professionnel="+221 33 123 45 67",
                proprietaire_id=str(autre.pk),
                utilisateur_id=str(autre_utilisateur.pk),
            ),
        )

        self.assertRedirects(
            response,
            self.url_entreprise,
            fetch_redirect_response=False,
        )

        self.assertEqual(
            self._etat_proprietaire(autre),
            avant_autre,
        )

        self.proprietaire.refresh_from_db()
        self.assertEqual(
            self.proprietaire.telephone_professionnel,
            "+221 33 123 45 67",
        )

    def test_formulaire_profil_ignore_telephone_professionnel(self):
        telephone_professionnel = (
            self.proprietaire.telephone_professionnel
        )

        response = self.client.post(
            self.url_profil,
            {
                "nom": self.proprietaire.nom,
                "telephone": "+221 77 123 45 67",
                "telephone_professionnel": "+221 33 111 11 11",
            },
        )

        self.assertRedirects(
            response,
            self.url_profil,
            fetch_redirect_response=False,
        )

        self.proprietaire.refresh_from_db()

        self.assertEqual(
            self.proprietaire.telephone,
            "+221 77 123 45 67",
        )
        self.assertEqual(
            self.proprietaire.telephone_professionnel,
            telephone_professionnel,
        )

    def test_absence_preuve_refuse_modification_sans_mutation(self):
        session = self.client.session
        session.pop(PREUVE_CONNEXION, None)
        session.save()

        avant = self._etat_proprietaire()

        response = self.client.post(
            self.url_entreprise,
            self._donnees_entreprise(
                telephone_professionnel="+221 33 123 45 67",
            ),
        )

        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            self._etat_proprietaire(),
            avant,
        )

    def test_accueil_affiche_les_deux_telephones(self):
        response = self.client.get(self.url_accueil)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Téléphone personnel")
        self.assertContains(response, "Téléphone professionnel")
        self.assertContains(
            response,
            self.proprietaire.telephone,
        )
        self.assertContains(
            response,
            self.proprietaire.telephone_professionnel,
        )