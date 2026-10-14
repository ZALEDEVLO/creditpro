from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import RequestFactory, TestCase, override_settings
from django.utils import timezone

from credit.models import Abonnement, Proprietaire
from credit.proprietaire_forms import (
    EntrepriseProprietaireForm,
    ProfilProprietaireForm,
)
from credit.proprietaire_services import (
    modifier_entreprise_proprietaire,
    modifier_profil_proprietaire,
)
from credit.tests.abonnement_fixtures import (
    preparer_abonnements_mouvements,
)
from credit.views import PREUVE_CONNEXION


@override_settings(USE_TZ=True, TIME_ZONE="Africa/Dakar")
class ProprietaireProfilServicesTests(TestCase):
    """Teste les formulaires, l'isolation et les services du profil."""

    def setUp(self):
        self.maintenant = timezone.now()
        self.factory = RequestFactory()

        self.utilisateur = get_user_model().objects.create_user(
            username="profil_services",
            password=None,
        )

        self.proprietaire = Proprietaire.objects.create(
            utilisateur=self.utilisateur,
            nom="Propriétaire initial",
            email="profil-services@example.com",
            email_verifie_le=(
                self.maintenant - timedelta(days=1)
            ),
            telephone="771234567",
            nom_activite="Entreprise initiale",
            adresse="Adresse initiale",
            telephone_professionnel="331234567",
            actif=True,
        )

        self.autre_utilisateur = (
            get_user_model().objects.create_user(
                username="autre_profil_services",
                password=None,
            )
        )

        self.autre_proprietaire = Proprietaire.objects.create(
            utilisateur=self.autre_utilisateur,
            nom="Autre propriétaire",
            email="autre-profil@example.com",
            email_verifie_le=(
                self.maintenant - timedelta(days=1)
            ),
            telephone_professionnel="339999999",
            actif=True,
        )

        self.donnees_profil = {
            "nom": " Nouveau propriétaire ",
            "telephone": " 779876543 ",
        }

        self.donnees_entreprise = {
            "nom_activite": " Nouvelle entreprise ",
            "adresse": " Nouvelle adresse ",
            "email_professionnel": " Contact@Entreprise.Example ",
            "telephone_professionnel": " 339876543 ",
            "secteur_activite": " Commerce ",
            "description_activite": " Vente de fournitures ",
        }

    # --------------------------------------------------
    # Outils communs
    # --------------------------------------------------
    def _requete(self):
        request = self.factory.post(
            "/mon-espace/profil/",
        )

        request.user = self.utilisateur
        request.session = {
            PREUVE_CONNEXION: {
                "utilisateur_id": str(self.utilisateur.pk),
                "email": self.proprietaire.email,
                "email_verifie_le": (
                    self.proprietaire.email_verifie_le.isoformat()
                ),
            },
        }

        return request

    def _etat_base(self):
        return {
            "proprietaires": list(
                Proprietaire.objects.order_by("pk").values()
            ),
            "utilisateurs": list(
                get_user_model().objects.order_by("pk").values()
            ),
            "abonnements": list(
                Abonnement.objects.order_by("pk").values()
            ),
        }

    def _operations(self):
        return (
            (
                modifier_profil_proprietaire,
                self.donnees_profil,
            ),
            (
                modifier_entreprise_proprietaire,
                self.donnees_entreprise,
            ),
        )

    def _verifier_refus(self, request):
        avant = self._etat_base()

        for service, donnees in self._operations():
            with self.subTest(service=service.__name__):
                with self.assertRaises(PermissionDenied):
                    service(
                        request=request,
                        donnees=donnees,
                    )

                self.assertEqual(
                    self._etat_base(),
                    avant,
                )

    # --------------------------------------------------
    # Formulaires
    # --------------------------------------------------
    def test_formulaires_exposent_uniquement_champs_autorises(self):
        self.assertEqual(
            tuple(ProfilProprietaireForm().fields),
            (
                "nom",
                "telephone",
            ),
        )

        self.assertEqual(
            tuple(EntrepriseProprietaireForm().fields),
            (
                "nom_activite",
                "adresse",
                "email_professionnel",
                "telephone_professionnel",
                "secteur_activite",
                "description_activite",
            ),
        )

    def test_formulaire_profil_refuse_nom_vide(self):
        formulaire = ProfilProprietaireForm(
            data={
                "nom": "   ",
                "telephone": "",
            },
            instance=self.proprietaire,
        )

        self.assertFalse(formulaire.is_valid())
        self.assertIn("nom", formulaire.errors)

    def test_formulaire_entreprise_refuse_email_invalide(self):
        donnees = {
            **self.donnees_entreprise,
            "email_professionnel": "pas-un-email",
        }

        formulaire = EntrepriseProprietaireForm(
            data=donnees,
            instance=self.proprietaire,
        )

        self.assertFalse(formulaire.is_valid())
        self.assertIn(
            "email_professionnel",
            formulaire.errors,
        )

    def test_formulaires_refusent_longueurs_excessives(self):
        cas = (
            (
                ProfilProprietaireForm,
                self.donnees_profil,
                "nom",
                151,
            ),
            (
                ProfilProprietaireForm,
                self.donnees_profil,
                "telephone",
                31,
            ),
            (
                EntrepriseProprietaireForm,
                self.donnees_entreprise,
                "telephone_professionnel",
                31,
            ),
            (
                EntrepriseProprietaireForm,
                self.donnees_entreprise,
                "secteur_activite",
                151,
            ),
            (
                EntrepriseProprietaireForm,
                self.donnees_entreprise,
                "description_activite",
                2001,
            ),
        )

        for classe, donnees, champ, longueur in cas:
            with self.subTest(champ=champ):
                formulaire = classe(
                    data={
                        **donnees,
                        champ: "x" * longueur,
                    },
                    instance=self.proprietaire,
                )

                self.assertFalse(formulaire.is_valid())
                self.assertIn(champ, formulaire.errors)

    # --------------------------------------------------
    # Enregistrement
    # --------------------------------------------------
    def test_service_profil_enregistre_uniquement_nom_et_telephone(self):
        email_avant = self.proprietaire.email
        verification_avant = (
            self.proprietaire.email_verifie_le
        )
        activite_avant = self.proprietaire.nom_activite
        inscription_avant = self.proprietaire.cree_le
        telephone_professionnel_avant = (
            self.proprietaire.telephone_professionnel
        )

        resultat = modifier_profil_proprietaire(
            request=self._requete(),
            donnees={
                **self.donnees_profil,
                "telephone_professionnel": "331111111",
            },
        )

        self.proprietaire.refresh_from_db()

        self.assertEqual(
            resultat.pk,
            self.proprietaire.pk,
        )
        self.assertEqual(
            self.proprietaire.nom,
            "Nouveau propriétaire",
        )
        self.assertEqual(
            self.proprietaire.telephone,
            "779876543",
        )
        self.assertEqual(
            self.proprietaire.telephone_professionnel,
            telephone_professionnel_avant,
        )
        self.assertEqual(
            self.proprietaire.email,
            email_avant,
        )
        self.assertEqual(
            self.proprietaire.email_verifie_le,
            verification_avant,
        )
        self.assertEqual(
            self.proprietaire.nom_activite,
            activite_avant,
        )
        self.assertEqual(
            self.proprietaire.cree_le,
            inscription_avant,
        )

    def test_service_entreprise_enregistre_et_normalise(self):
        nom_avant = self.proprietaire.nom
        email_avant = self.proprietaire.email
        verification_avant = (
            self.proprietaire.email_verifie_le
        )
        telephone_personnel_avant = self.proprietaire.telephone

        modifier_entreprise_proprietaire(
            request=self._requete(),
            donnees={
                **self.donnees_entreprise,
                "telephone": "771111111",
            },
        )

        self.proprietaire.refresh_from_db()

        self.assertEqual(
            self.proprietaire.nom_activite,
            "Nouvelle entreprise",
        )
        self.assertEqual(
            self.proprietaire.adresse,
            "Nouvelle adresse",
        )
        self.assertEqual(
            self.proprietaire.email_professionnel,
            "contact@entreprise.example",
        )
        self.assertEqual(
            self.proprietaire.telephone_professionnel,
            "339876543",
        )
        self.assertEqual(
            self.proprietaire.secteur_activite,
            "Commerce",
        )
        self.assertEqual(
            self.proprietaire.description_activite,
            "Vente de fournitures",
        )
        self.assertEqual(
            self.proprietaire.nom,
            nom_avant,
        )
        self.assertEqual(
            self.proprietaire.telephone,
            telephone_personnel_avant,
        )
        self.assertEqual(
            self.proprietaire.email,
            email_avant,
        )
        self.assertEqual(
            self.proprietaire.email_verifie_le,
            verification_avant,
        )

    def test_services_autorises_sans_abonnement(self):
        self.assertFalse(
            Abonnement.objects.filter(
                proprietaire=self.proprietaire,
            ).exists()
        )

        for service, donnees in self._operations():
            with self.subTest(service=service.__name__):
                resultat = service(
                    request=self._requete(),
                    donnees=donnees,
                )
                self.assertEqual(
                    resultat.pk,
                    self.proprietaire.pk,
                )

        self.assertEqual(
            Abonnement.objects.count(),
            0,
        )

    def test_services_autorises_apres_expiration(self):
        preparer_abonnements_mouvements(
            self.proprietaire,
        )

        Abonnement.objects.filter(
            proprietaire=self.proprietaire,
        ).update(
            debut_le=(
                self.maintenant - timedelta(days=40)
            ),
            echeance_le=(
                self.maintenant - timedelta(days=10)
            ),
            fin_grace_le=(
                self.maintenant - timedelta(days=7)
            ),
        )

        abonnements_avant = list(
            Abonnement.objects.order_by("pk").values()
        )

        for service, donnees in self._operations():
            with self.subTest(service=service.__name__):
                resultat = service(
                    request=self._requete(),
                    donnees=donnees,
                )
                self.assertEqual(
                    resultat.pk,
                    self.proprietaire.pk,
                )

        self.assertEqual(
            list(
                Abonnement.objects.order_by("pk").values()
            ),
            abonnements_avant,
        )

    # --------------------------------------------------
    # Champs sensibles et isolation
    # --------------------------------------------------
    def test_donnees_forgees_ne_modifient_pas_champs_sensibles(self):
        champs_sensibles = (
            "utilisateur_id",
            "email",
            "email_verifie_le",
            "actif",
            "cree_le",
            "photo",
            "logo",
        )

        avant = {
            champ: getattr(self.proprietaire, champ)
            for champ in champs_sensibles
        }

        autre_avant = list(
            Proprietaire.objects.filter(
                pk=self.autre_proprietaire.pk,
            ).values()
        )

        donnees_forgees = {
            "pk": str(self.autre_proprietaire.pk),
            "proprietaire_id": str(
                self.autre_proprietaire.pk
            ),
            "utilisateur": str(
                self.autre_utilisateur.pk
            ),
            "email": "pirate@example.com",
            "email_verifie_le": "",
            "actif": "",
            "cree_le": "2099-01-01",
            "photo": "photo-etrangere.png",
            "logo": "logo-etranger.png",
            "is_staff": "1",
            "is_superuser": "1",
            "debut_le": "2099-01-01",
        }

        for service, donnees in self._operations():
            with self.subTest(service=service.__name__):
                service(
                    request=self._requete(),
                    donnees={
                        **donnees,
                        **donnees_forgees,
                    },
                )

                self.proprietaire.refresh_from_db()

                for champ in champs_sensibles:
                    self.assertEqual(
                        getattr(self.proprietaire, champ),
                        avant[champ],
                    )

        self.utilisateur.refresh_from_db()

        self.assertFalse(self.utilisateur.is_staff)
        self.assertFalse(self.utilisateur.is_superuser)
        self.assertEqual(
            Abonnement.objects.count(),
            0,
        )
        self.assertEqual(
            list(
                Proprietaire.objects.filter(
                    pk=self.autre_proprietaire.pk,
                ).values()
            ),
            autre_avant,
        )

    # --------------------------------------------------
    # Refus sans mutation
    # --------------------------------------------------
    def test_services_refusent_absence_preuve_connexion(self):
        request = self._requete()
        request.session.clear()

        self._verifier_refus(request)

    def test_services_refusent_preuve_invalide(self):
        valeurs = {
            "utilisateur_id": "autre-identifiant",
            "email": "autre@example.com",
            "email_verifie_le": "date-invalide",
        }

        for champ, valeur in valeurs.items():
            with self.subTest(champ=champ):
                request = self._requete()
                request.session[PREUVE_CONNEXION][champ] = valeur

                self._verifier_refus(request)

    def test_services_refusent_donnees_invalides_sans_mutation(self):
        cas = (
            (
                modifier_profil_proprietaire,
                {
                    "nom": "",
                    "telephone": "779876543",
                },
                "nom",
            ),
            (
                modifier_entreprise_proprietaire,
                {
                    **self.donnees_entreprise,
                    "email_professionnel": "invalide",
                },
                "email_professionnel",
            ),
            (
                modifier_entreprise_proprietaire,
                {
                    **self.donnees_entreprise,
                    "telephone_professionnel": "1" * 31,
                },
                "telephone_professionnel",
            ),
        )

        avant = self._etat_base()

        for service, donnees, champ in cas:
            with self.subTest(
                service=service.__name__,
                champ=champ,
            ):
                with self.assertRaises(ValidationError) as erreur:
                    service(
                        request=self._requete(),
                        donnees=donnees,
                    )

                self.assertIn(
                    champ,
                    erreur.exception.message_dict,
                )
                self.assertEqual(
                    self._etat_base(),
                    avant,
                )

    def test_services_relisent_etat_compte_en_base(self):
        cas = (
            {"is_active": False},
            {"is_staff": True},
            {"is_superuser": True},
        )

        for valeurs in cas:
            with self.subTest(**valeurs):
                get_user_model().objects.filter(
                    pk=self.utilisateur.pk,
                ).update(
                    is_active=True,
                    is_staff=False,
                    is_superuser=False,
                )

                request = self._requete()

                # La requête conserve volontairement l'ancien
                # objet utilisateur, tandis que la base change.
                get_user_model().objects.filter(
                    pk=self.utilisateur.pk,
                ).update(**valeurs)

                self._verifier_refus(request)

    def test_services_refusent_espace_desactive(self):
        Proprietaire.objects.filter(
            pk=self.proprietaire.pk,
        ).update(actif=False)

        self._verifier_refus(
            self._requete(),
        )

    def test_services_refusent_utilisateur_anonyme(self):
        request = self._requete()
        request.user = AnonymousUser()

        self._verifier_refus(request)