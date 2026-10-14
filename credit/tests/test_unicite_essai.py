from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from credit.abonnement_services import attribuer_essai_gratuit
from credit.models import (
    Abonnement,
    OffreAbonnement,
    Proprietaire,
    TypeOffreAbonnement,
)
from credit.tests.abonnement_fixtures import (
    preparer_configuration_essai,
)


class UniciteEssaiTests(TestCase):
    def setUp(self):
        self.parametres, self.offre_essai = (
            preparer_configuration_essai()
        )

        utilisateur = get_user_model().objects.create_user(
            username="unicite_essai",
            password=None,
        )

        self.proprietaire = Proprietaire.objects.create(
            utilisateur=utilisateur,
            nom="Propriétaire unicité",
            email="unicite@example.com",
            email_verifie_le=timezone.now(),
            actif=True,
        )

        inscription = timezone.now() - timedelta(days=5)

        Proprietaire.objects.filter(
            pk=self.proprietaire.pk,
        ).update(cree_le=inscription)

        self.proprietaire.refresh_from_db()

        self.offre_mensuelle = OffreAbonnement.objects.create(
            code="mensuelle-unicite",
            nom="Mensuelle de test",
            type_offre=TypeOffreAbonnement.MENSUELLE,
            prix=Decimal("3000"),
            active=True,
        )

    def _nouvelle_periode(self, offre):
        debut = self.proprietaire.cree_le
        echeance = debut + timedelta(days=30)

        return Abonnement(
            proprietaire=self.proprietaire,
            offre=offre,
            nom_offre_applique=offre.nom,
            type_offre_applique=offre.type_offre,
            prix_applique=offre.prix,
            debut_le=debut,
            echeance_le=echeance,
            fin_grace_le=echeance + timedelta(days=3),
        )

    def _creer_essai_service(self):
        return attribuer_essai_gratuit(
            proprietaire_id=self.proprietaire.pk,
        )

    def test_service_cree_essai_avec_marqueur_calcule(self):
        essai, cree = self._creer_essai_service()

        essai.refresh_from_db()

        self.assertTrue(cree)
        self.assertEqual(essai.marqueur_essai, 1)
        self.assertEqual(
            essai.debut_le,
            self.proprietaire.cree_le,
        )
        self.assertEqual(
            essai.echeance_le,
            self.proprietaire.cree_le
            + timedelta(days=self.parametres.duree_essai_jours),
        )

    def test_deuxieme_insertion_directe_essai_refusee(self):
        self._creer_essai_service()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self._nouvelle_periode(
                    self.offre_essai,
                ).save()

        self.assertEqual(
            Abonnement.objects.filter(
                proprietaire=self.proprietaire,
                type_offre_applique=TypeOffreAbonnement.ESSAI,
            ).count(),
            1,
        )

    def test_bulk_create_ne_contourne_pas_unicite(self):
        self._creer_essai_service()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Abonnement.objects.bulk_create([
                    self._nouvelle_periode(
                        self.offre_essai,
                    ),
                ])

        self.assertEqual(Abonnement.objects.count(), 1)

    def test_essai_annule_compte_toujours_pour_unicite(self):
        essai, _ = self._creer_essai_service()

        essai.annule_le = timezone.now()
        essai.motif_annulation = "Annulation de test."
        essai.save(update_fields=[
            "annule_le",
            "motif_annulation",
        ])

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self._nouvelle_periode(
                    self.offre_essai,
                ).save()

        self.assertEqual(Abonnement.objects.count(), 1)

    def test_essai_expire_compte_toujours_pour_unicite(self):
        essai, _ = self._creer_essai_service()

        debut = timezone.now() - timedelta(days=60)

        Abonnement.objects.filter(pk=essai.pk).update(
            debut_le=debut,
            echeance_le=debut + timedelta(days=22),
            fin_grace_le=debut + timedelta(days=25),
        )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self._nouvelle_periode(
                    self.offre_essai,
                ).save()

        self.assertEqual(Abonnement.objects.count(), 1)

    def test_plusieurs_periodes_payantes_autorisees(self):
        self._creer_essai_service()

        premiere = self._nouvelle_periode(
            self.offre_mensuelle,
        )
        premiere.save()

        seconde = self._nouvelle_periode(
            self.offre_mensuelle,
        )
        seconde.save()

        premiere.refresh_from_db()
        seconde.refresh_from_db()

        self.assertIsNone(premiere.marqueur_essai)
        self.assertIsNone(seconde.marqueur_essai)
        self.assertEqual(
            Abonnement.objects.filter(
                proprietaire=self.proprietaire,
            ).count(),
            3,
        )

    def test_proprietaires_distincts_peuvent_recevoir_un_essai(self):
        self._creer_essai_service()

        utilisateur = get_user_model().objects.create_user(
            username="unicite_autre",
            password=None,
        )

        autre = Proprietaire.objects.create(
            utilisateur=utilisateur,
            nom="Autre propriétaire",
            email="unicite-autre@example.com",
            email_verifie_le=timezone.now(),
            actif=True,
        )

        essai, cree = attribuer_essai_gratuit(
            proprietaire_id=autre.pk,
        )

        essai.refresh_from_db()

        self.assertTrue(cree)
        self.assertEqual(essai.marqueur_essai, 1)
        self.assertEqual(
            Abonnement.objects.filter(
                type_offre_applique=TypeOffreAbonnement.ESSAI,
            ).count(),
            2,
        )

    def test_update_ne_transforme_pas_periode_payante_en_second_essai(self):
        self._creer_essai_service()

        payant = self._nouvelle_periode(
            self.offre_mensuelle,
        )
        payant.save()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Abonnement.objects.filter(
                    pk=payant.pk,
                ).update(
                    offre=self.offre_essai,
                    nom_offre_applique=self.offre_essai.nom,
                    type_offre_applique=TypeOffreAbonnement.ESSAI,
                    prix_applique=Decimal("0"),
                )

        payant.refresh_from_db()

        self.assertEqual(
            payant.type_offre_applique,
            TypeOffreAbonnement.MENSUELLE,
        )
        self.assertIsNone(payant.marqueur_essai)

    def test_second_appel_service_conserve_periode_existante(self):
        premier, cree = self._creer_essai_service()
        self.assertTrue(cree)

        avant = Abonnement.objects.values().get(
            pk=premier.pk,
        )

        second, cree = self._creer_essai_service()

        self.assertFalse(cree)
        self.assertEqual(second.pk, premier.pk)
        self.assertEqual(
            Abonnement.objects.values().get(pk=premier.pk),
            avant,
        )