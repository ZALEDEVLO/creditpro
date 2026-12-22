from datetime import timedelta
from decimal import Decimal
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.utils import timezone

from credit.abonnement_acces_services import (
    ecriture_metier_autorisee,
)
from credit.abonnement_services import (
    attribuer_essai_gratuit,
    etat_abonnement,
)
from credit.models import (
    Abonnement,
    OffreAbonnement,
    ParametresAbonnement,
    Proprietaire,
    TypeOffreAbonnement,
)
from credit.tests.abonnement_fixtures import (
    preparer_configuration_essai,
)


@override_settings(USE_TZ=True, TIME_ZONE="Africa/Dakar")
class RattrapageEssaisProprietairesTests(TestCase):
    def setUp(self):
        self.maintenant = timezone.now()

        self.parametres, self.offre = (
            preparer_configuration_essai()
        )

        self.utilisateur = get_user_model().objects.create_user(
            username="rattrapage_principal",
            password=None,
        )

        self.proprietaire = Proprietaire.objects.create(
            utilisateur=self.utilisateur,
            nom="Propriétaire à rattraper",
            email="rattrapage@example.com",
            email_verifie_le=self.maintenant,
            actif=True,
        )

        self.inscription = (
            self.maintenant - timedelta(days=5)
        )

        self._fixer_inscription(
            self.proprietaire,
            self.inscription,
        )

    def _fixer_inscription(self, proprietaire, date):
        Proprietaire.objects.filter(
            pk=proprietaire.pk,
        ).update(cree_le=date)

        proprietaire.refresh_from_db()

    def _commande(self, *arguments, **options):
        sortie = StringIO()
        erreurs = StringIO()

        call_command(
            "rattraper_essais_proprietaires",
            *arguments,
            stdout=sortie,
            stderr=erreurs,
            **options,
        )

        return sortie.getvalue(), erreurs.getvalue()

    def _etat_base(self):
        return {
            "utilisateurs": list(
                get_user_model().objects.order_by("pk").values()
            ),
            "proprietaires": list(
                Proprietaire.objects.order_by("pk").values()
            ),
            "abonnements": list(
                Abonnement.objects.order_by("pk").values()
            ),
            "offres": list(
                OffreAbonnement.objects.order_by("pk").values()
            ),
            "parametres": list(
                ParametresAbonnement.objects.order_by("pk").values()
            ),
        }

    def test_simulation_par_defaut_sans_mutation(self):
        avant = self._etat_base()

        sortie, erreurs = self._commande()

        self.assertIn("Mode : SIMULATION", sortie)
        self.assertIn("À CRÉER", sortie)
        self.assertIn("Simulés : 1", sortie)
        self.assertIn(
            "aucune donnée modifiée",
            sortie,
        )
        self.assertEqual(erreurs, "")
        self.assertEqual(self._etat_base(), avant)

    def test_application_cree_essai_depuis_inscription(self):
        proprietaires_avant = list(
            Proprietaire.objects.order_by("pk").values()
        )

        sortie, erreurs = self._commande(
            "--appliquer",
        )

        essai = Abonnement.objects.get(
            proprietaire=self.proprietaire,
        )

        self.assertEqual(
            essai.type_offre_applique,
            TypeOffreAbonnement.ESSAI,
        )
        self.assertEqual(
            essai.debut_le,
            self.inscription,
        )
        self.assertEqual(
            essai.echeance_le,
            self.inscription + timedelta(days=30),
        )
        self.assertEqual(
            essai.fin_grace_le,
            self.inscription + timedelta(days=33),
        )
        self.assertTrue(
            ecriture_metier_autorisee(
                self.proprietaire,
                maintenant=self.maintenant,
            ),
        )
        self.assertIn("Créés : 1", sortie)
        self.assertEqual(erreurs, "")
        self.assertEqual(
            list(Proprietaire.objects.order_by("pk").values()),
            proprietaires_avant,
        )

    def test_inscription_ancienne_cree_periode_deja_expiree_ecriture_autorisee(self):
        inscription = (
            self.maintenant - timedelta(days=40)
        )

        self._fixer_inscription(
            self.proprietaire,
            inscription,
        )

        self._commande("--appliquer")

        essai = Abonnement.objects.get(
            proprietaire=self.proprietaire,
        )

        self.assertEqual(essai.debut_le, inscription)
        self.assertEqual(
            etat_abonnement(
                essai,
                self.maintenant,
                parametres=self.parametres,
            ),
            "expire",
        )
        self.assertTrue(
            ecriture_metier_autorisee(
                self.proprietaire,
                maintenant=self.maintenant,
            ),
        )

    def test_inscription_en_grace_conserve_grace_restante(self):
        inscription = (
            self.maintenant - timedelta(days=31)
        )

        self._fixer_inscription(
            self.proprietaire,
            inscription,
        )

        self._commande("--appliquer")

        essai = Abonnement.objects.get(
            proprietaire=self.proprietaire,
        )

        self.assertEqual(
            etat_abonnement(
                essai,
                self.maintenant,
                parametres=self.parametres,
            ),
            "grace",
        )
        self.assertTrue(
            ecriture_metier_autorisee(
                self.proprietaire,
                maintenant=self.maintenant,
            ),
        )

    def test_essai_existant_non_modifie(self):
        attribuer_essai_gratuit(
            proprietaire_id=self.proprietaire.pk,
        )

        avant = self._etat_base()

        sortie, _ = self._commande("--appliquer")

        self.assertIn("essai_deja_present", sortie)
        self.assertEqual(self._etat_base(), avant)

    def test_essai_annule_non_recree(self):
        essai, _ = attribuer_essai_gratuit(
            proprietaire_id=self.proprietaire.pk,
        )

        essai.annule_le = self.maintenant
        essai.motif_annulation = "Annulation de test."
        essai.save(update_fields=[
            "annule_le",
            "motif_annulation",
        ])

        avant = self._etat_base()

        self._commande("--appliquer")

        self.assertEqual(self._etat_base(), avant)
        self.assertEqual(Abonnement.objects.count(), 1)

    def test_historique_payant_ignore(self):
        offre = OffreAbonnement.objects.create(
            code="mensuelle-rattrapage",
            nom="Mensuelle de test",
            type_offre=TypeOffreAbonnement.MENSUELLE,
            prix=Decimal("3000"),
            active=True,
        )

        Abonnement.objects.create(
            proprietaire=self.proprietaire,
            offre=offre,
            nom_offre_applique=offre.nom,
            type_offre_applique=offre.type_offre,
            prix_applique=offre.prix,
            debut_le=self.maintenant - timedelta(days=1),
            echeance_le=self.maintenant + timedelta(days=29),
            fin_grace_le=self.maintenant + timedelta(days=32),
        )

        avant = self._etat_base()

        sortie, _ = self._commande("--appliquer")

        self.assertIn("historique_deja_present", sortie)
        self.assertEqual(self._etat_base(), avant)

    def test_comptes_et_espaces_non_eligibles_ignores(self):
        cas = (
            ("espace", {"actif": False}),
            ("utilisateur", {"is_active": False}),
            ("utilisateur", {"is_staff": True}),
            ("utilisateur", {"is_superuser": True}),
        )

        for cible, valeurs in cas:
            with self.subTest(cible=cible, valeurs=valeurs):
                Proprietaire.objects.filter(
                    pk=self.proprietaire.pk,
                ).update(actif=True)

                get_user_model().objects.filter(
                    pk=self.utilisateur.pk,
                ).update(
                    is_active=True,
                    is_staff=False,
                    is_superuser=False,
                )

                if cible == "espace":
                    Proprietaire.objects.filter(
                        pk=self.proprietaire.pk,
                    ).update(**valeurs)
                else:
                    get_user_model().objects.filter(
                        pk=self.utilisateur.pk,
                    ).update(**valeurs)

                avant = self._etat_base()

                self._commande("--appliquer")

                self.assertEqual(self._etat_base(), avant)

    def test_email_non_verifie_ignore(self):
        Proprietaire.objects.filter(
            pk=self.proprietaire.pk,
        ).update(email_verifie_le=None)

        avant = self._etat_base()

        sortie, _ = self._commande("--appliquer")

        self.assertIn("email_non_verifie", sortie)
        self.assertEqual(self._etat_base(), avant)

    def test_duree_reelle_configuree_utilisee(self):
        self.parametres.duree_essai_jours = 22
        self.parametres.save(
            update_fields=["duree_essai_jours"],
        )

        self._commande("--appliquer")

        essai = Abonnement.objects.get(
            proprietaire=self.proprietaire,
        )

        self.assertEqual(
            essai.echeance_le,
            self.inscription + timedelta(days=22),
        )
        self.assertEqual(
            essai.fin_grace_le,
            self.inscription + timedelta(days=25),
        )

    def test_configuration_absente_refuse_sans_creation(self):
        self.parametres.delete()
        avant = self._etat_base()

        with self.assertRaises(CommandError):
            self._commande("--appliquer")

        self.assertEqual(self._etat_base(), avant)

    def test_essai_desactive_refuse_sans_modification(self):
        self.parametres.essai_active = False
        self.parametres.save(
            update_fields=["essai_active"],
        )

        avant = self._etat_base()

        with self.assertRaises(CommandError):
            self._commande("--appliquer")

        self.assertEqual(self._etat_base(), avant)

    def test_offre_absente_refuse_sans_modification(self):
        self.offre.delete()
        avant = self._etat_base()

        with self.assertRaises(CommandError):
            self._commande("--appliquer")

        self.assertEqual(self._etat_base(), avant)

    def test_deux_applications_ne_creent_pas_deux_essais(self):
        self._commande("--appliquer")
        avant = self._etat_base()

        self._commande("--appliquer")

        self.assertEqual(Abonnement.objects.count(), 1)
        self.assertEqual(self._etat_base(), avant)

    def test_filtre_proprietaire_limite_application(self):
        autre_utilisateur = get_user_model().objects.create_user(
            username="rattrapage_autre",
            password=None,
        )

        autre = Proprietaire.objects.create(
            utilisateur=autre_utilisateur,
            nom="Autre propriétaire",
            email="autre-rattrapage@example.com",
            email_verifie_le=self.maintenant,
            actif=True,
        )

        self._fixer_inscription(
            autre,
            self.inscription,
        )

        self._commande(
            "--appliquer",
            "--proprietaire-id",
            str(self.proprietaire.pk),
        )

        self.assertTrue(
            Abonnement.objects.filter(
                proprietaire=self.proprietaire,
            ).exists(),
        )
        self.assertFalse(
            Abonnement.objects.filter(
                proprietaire=autre,
            ).exists(),
        )

    def test_identifiant_inexistant_refuse(self):
        avant = self._etat_base()

        with self.assertRaises(CommandError):
            self._commande(
                "--proprietaire-id",
                "999999999",
            )

        self.assertEqual(self._etat_base(), avant)

    def test_inscription_future_ignoree(self):
        self._fixer_inscription(
            self.proprietaire,
            self.maintenant + timedelta(days=1),
        )

        avant = self._etat_base()

        sortie, _ = self._commande("--appliquer")

        self.assertIn("inscription_future", sortie)
        self.assertEqual(self._etat_base(), avant)