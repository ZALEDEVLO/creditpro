from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.test import TestCase, override_settings
from django.utils import timezone

from credit.abonnement_acces_services import (
    ecriture_metier_autorisee,
    exiger_ecriture_metier,
)
from credit.models import (
    Abonnement,
    OffreAbonnement,
    Proprietaire,
    TypeOffreAbonnement,
)


@override_settings(USE_TZ=True, TIME_ZONE="Africa/Dakar")
class AbonnementAccesServicesTests(TestCase):
    """Accès métier piloté par l'activation manuelle de l'espace."""

    def setUp(self):
        self.maintenant = timezone.now()

        self.utilisateur = (
            get_user_model().objects.create_user(
                username="proprietaire_test_acces_abonnement",
                password=None,
                is_active=True,
                is_staff=False,
                is_superuser=False,
            )
        )

        self.proprietaire = Proprietaire.objects.create(
            utilisateur=self.utilisateur,
            nom="Propriétaire de test accès",
            email="acces-abonnement@example.com",
            email_verifie_le=(
                self.maintenant - timedelta(days=1)
            ),
            actif=True,
        )

        self.offre = OffreAbonnement.objects.create(
            code="mensuelle",
            nom="Mensuelle",
            type_offre=TypeOffreAbonnement.MENSUELLE,
            prix=Decimal("3000"),
            active=True,
        )

    def _creer_periode(
        self,
        *,
        debut_le=None,
        echeance_le=None,
        fin_grace_le=None,
        annule_le=None,
        offre=None,
    ):
        if offre is None:
            offre = self.offre

        if debut_le is None:
            debut_le = self.maintenant - timedelta(days=10)

        if echeance_le is None:
            echeance_le = self.maintenant + timedelta(days=20)

        if fin_grace_le is None:
            fin_grace_le = echeance_le + timedelta(days=3)

        return Abonnement.objects.create(
            proprietaire=self.proprietaire,
            offre=offre,
            nom_offre_applique=offre.nom,
            type_offre_applique=offre.type_offre,
            prix_applique=offre.prix,
            debut_le=debut_le,
            echeance_le=echeance_le,
            fin_grace_le=fin_grace_le,
            annule_le=annule_le,
            motif_annulation=(
                "Annulation de test."
                if annule_le is not None
                else ""
            ),
        )

    def _autorisee(self, maintenant=None):
        return ecriture_metier_autorisee(
            self.proprietaire,
            maintenant=(
                self.maintenant
                if maintenant is None
                else maintenant
            ),
        )

    def test_sans_abonnement_ecriture_autorisee(self):
        self.assertEqual(Abonnement.objects.count(), 0)

        self.assertTrue(self._autorisee())

        self.assertIsNone(
            exiger_ecriture_metier(
                self.proprietaire,
                maintenant=self.maintenant,
            )
        )

        self.assertEqual(Abonnement.objects.count(), 0)

    def test_periode_active_ecriture_autorisee(self):
        self._creer_periode()

        self.assertTrue(self._autorisee())

    def test_debut_de_periode_ne_conditionne_plus_acces(self):
        periode = self._creer_periode(
            debut_le=self.maintenant,
        )

        self.assertTrue(
            self._autorisee(
                periode.debut_le - timedelta(seconds=1),
            )
        )

        self.assertTrue(
            self._autorisee(periode.debut_le)
        )

    def test_grace_autorise_ecriture_a_lecheance(self):
        periode = self._creer_periode(
            echeance_le=self.maintenant,
            fin_grace_le=(
                self.maintenant + timedelta(days=3)
            ),
        )

        self.assertTrue(
            self._autorisee(periode.echeance_le)
        )

        self.assertTrue(
            self._autorisee(
                periode.fin_grace_le - timedelta(seconds=1),
            )
        )

    def test_fin_grace_exacte_ne_bloque_plus_ecriture(self):
        periode = self._creer_periode(
            echeance_le=(
                self.maintenant - timedelta(days=3)
            ),
            fin_grace_le=self.maintenant,
        )

        self.assertTrue(
            self._autorisee(periode.fin_grace_le)
        )

        self.assertTrue(
            self._autorisee(
                periode.fin_grace_le + timedelta(days=30),
            )
        )

    def test_sans_grace_ecriture_autorisee_a_lecheance(self):
        periode = self._creer_periode(
            echeance_le=self.maintenant,
            fin_grace_le=self.maintenant,
        )

        self.assertTrue(
            self._autorisee(
                periode.echeance_le - timedelta(seconds=1),
            )
        )

        self.assertTrue(
            self._autorisee(periode.echeance_le)
        )

    def test_periode_future_ne_bloque_pas_espace_actif(self):
        self._creer_periode(
            debut_le=(
                self.maintenant + timedelta(days=1)
            ),
            echeance_le=(
                self.maintenant + timedelta(days=31)
            ),
            fin_grace_le=(
                self.maintenant + timedelta(days=34)
            ),
        )

        self.assertTrue(self._autorisee())

    def test_annulation_abonnement_ne_suspend_pas_espace(self):
        self._creer_periode(
            annule_le=(
                self.maintenant - timedelta(minutes=1)
            ),
        )

        self.assertTrue(self._autorisee())

        self.proprietaire.refresh_from_db()
        self.assertTrue(self.proprietaire.actif)

    def test_ancienne_periode_expiree_ne_bloque_pas_espace(self):
        self._creer_periode(
            debut_le=(
                self.maintenant - timedelta(days=70)
            ),
            echeance_le=(
                self.maintenant - timedelta(days=40)
            ),
            fin_grace_le=(
                self.maintenant - timedelta(days=37)
            ),
        )

        self.assertTrue(self._autorisee())

        self._creer_periode()

        self.assertTrue(self._autorisee())

    def test_suspension_en_base_refuse_meme_avec_objet_ancien(self):
        self._creer_periode()

        self.assertTrue(self.proprietaire.actif)
        self.assertTrue(self._autorisee())

        Proprietaire.objects.filter(
            pk=self.proprietaire.pk,
        ).update(actif=False)

        self.assertTrue(self.proprietaire.actif)
        self.assertFalse(self._autorisee())

        with self.assertRaises(PermissionDenied):
            exiger_ecriture_metier(
                self.proprietaire,
                maintenant=self.maintenant,
            )

    def test_compte_inactif_ou_administratif_refuse(self):
        self._creer_periode()

        profils = (
            {
                "is_active": False,
                "is_staff": False,
                "is_superuser": False,
            },
            {
                "is_active": True,
                "is_staff": True,
                "is_superuser": False,
            },
            {
                "is_active": True,
                "is_staff": False,
                "is_superuser": True,
            },
        )

        for profil in profils:
            with self.subTest(profil=profil):
                get_user_model().objects.filter(
                    pk=self.utilisateur.pk,
                ).update(**profil)

                self.assertFalse(self._autorisee())

    def test_email_non_verifie_refuse(self):
        self._creer_periode()

        Proprietaire.objects.filter(
            pk=self.proprietaire.pk,
        ).update(email_verifie_le=None)

        self.assertFalse(self._autorisee())

    def test_reactivation_espace_redonne_acces_sans_abonnement(self):
        self.assertEqual(Abonnement.objects.count(), 0)

        Proprietaire.objects.filter(
            pk=self.proprietaire.pk,
        ).update(actif=False)

        self.assertFalse(self._autorisee())

        Proprietaire.objects.filter(
            pk=self.proprietaire.pk,
        ).update(actif=True)

        self.assertTrue(self._autorisee())
        self.assertEqual(Abonnement.objects.count(), 0)

    def test_verification_acces_ne_modifie_pas_les_periodes(self):
        self._creer_periode(
            debut_le=(
                self.maintenant - timedelta(days=70)
            ),
            echeance_le=(
                self.maintenant - timedelta(days=40)
            ),
            fin_grace_le=(
                self.maintenant - timedelta(days=37)
            ),
        )

        avant = list(
            Abonnement.objects
            .order_by("pk")
            .values()
        )

        self.assertTrue(self._autorisee())

        self.assertIsNone(
            exiger_ecriture_metier(
                self.proprietaire,
                maintenant=self.maintenant,
            )
        )

        apres = list(
            Abonnement.objects
            .order_by("pk")
            .values()
        )

        self.assertEqual(apres, avant)

    def test_proprietaire_invalide_refuse_sans_requete(self):
        valeurs = (
            None,
            object(),
            Proprietaire(),
        )

        for valeur in valeurs:
            with self.subTest(valeur=type(valeur).__name__):
                with self.assertNumQueries(0):
                    self.assertFalse(
                        ecriture_metier_autorisee(
                            valeur,
                            maintenant=self.maintenant,
                        )
                    )

    def test_essai_expire_ne_bloque_plus_espace_actif(self):
        offre_essai = OffreAbonnement.objects.create(
            code="essai",
            nom="Essai gratuit",
            type_offre=TypeOffreAbonnement.ESSAI,
            prix=Decimal("0"),
            active=True,
        )

        periode = self._creer_periode(
            offre=offre_essai,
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

        anciennes_dates = (
            periode.debut_le,
            periode.echeance_le,
            periode.fin_grace_le,
        )

        self.assertTrue(self._autorisee())

        periode.refresh_from_db()

        self.assertEqual(
            (
                periode.debut_le,
                periode.echeance_le,
                periode.fin_grace_le,
            ),
            anciennes_dates,
        )
