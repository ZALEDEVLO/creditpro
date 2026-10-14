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
    ):
        if debut_le is None:
            debut_le = self.maintenant - timedelta(days=10)

        if echeance_le is None:
            echeance_le = self.maintenant + timedelta(days=20)

        if fin_grace_le is None:
            fin_grace_le = echeance_le + timedelta(days=3)

        return Abonnement.objects.create(
            proprietaire=self.proprietaire,
            offre=self.offre,
            nom_offre_applique=self.offre.nom,
            type_offre_applique=self.offre.type_offre,
            prix_applique=self.offre.prix,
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

    def test_sans_abonnement_ecriture_refusee(self):
        self.assertFalse(self._autorisee())

        with self.assertRaises(PermissionDenied):
            exiger_ecriture_metier(
                self.proprietaire,
                maintenant=self.maintenant,
            )

    def test_periode_active_ecriture_autorisee(self):
        self._creer_periode()

        self.assertTrue(self._autorisee())

        self.assertIsNone(
            exiger_ecriture_metier(
                self.proprietaire,
                maintenant=self.maintenant,
            )
        )

    def test_ecriture_autorisee_au_debut_exact(self):
        periode = self._creer_periode(
            debut_le=self.maintenant,
        )

        self.assertFalse(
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

    def test_fin_grace_exacte_refuse_ecriture(self):
        periode = self._creer_periode(
            echeance_le=(
                self.maintenant - timedelta(days=3)
            ),
            fin_grace_le=self.maintenant,
        )

        self.assertFalse(
            self._autorisee(periode.fin_grace_le)
        )

    def test_sans_grace_refus_a_lecheance(self):
        periode = self._creer_periode(
            echeance_le=self.maintenant,
            fin_grace_le=self.maintenant,
        )

        self.assertTrue(
            self._autorisee(
                periode.echeance_le - timedelta(seconds=1),
            )
        )
        self.assertFalse(
            self._autorisee(periode.echeance_le)
        )

    def test_periode_future_ne_donne_pas_acces(self):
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

        self.assertFalse(self._autorisee())

    def test_periode_annulee_ne_donne_pas_acces(self):
        self._creer_periode(
            annule_le=(
                self.maintenant - timedelta(minutes=1)
            ),
        )

        self.assertFalse(self._autorisee())

    def test_ancienne_periode_expiree_ne_bloque_pas_periode_active(self):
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

        self.assertFalse(self._autorisee())

        self._creer_periode()

        self.assertTrue(self._autorisee())

    def test_suspension_en_base_refuse_meme_avec_objet_ancien(self):
        self._creer_periode()

        self.assertTrue(self.proprietaire.actif)
        self.assertTrue(self._autorisee())

        Proprietaire.objects.filter(
            pk=self.proprietaire.pk,
        ).update(actif=False)

        # L'objet en mémoire reste actif, mais le service relit la base.
        self.assertTrue(self.proprietaire.actif)
        self.assertFalse(self._autorisee())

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