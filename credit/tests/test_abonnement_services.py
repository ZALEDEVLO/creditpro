from datetime import datetime, timedelta, timezone as datetime_timezone
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from credit.abonnement_acces_services import (
    ecriture_metier_autorisee,
)
from credit.abonnement_services import (
    abonnement_expire_bientot,
    ajouter_mois_calendaires,
    attribuer_essai_gratuit,
    calculer_dates_abonnement,
    etat_abonnement,
)
from credit.models import (
    Abonnement,
    OffreAbonnement,
    ParametresAbonnement,
    Proprietaire,
    RegleExpirationAbonnement,
    TypeOffreAbonnement,
)


# ==================================================
# TESTS DES DATES ET DES ÉTATS, SANS BASE DE DONNÉES
# ==================================================
@override_settings(USE_TZ=True, TIME_ZONE="Africa/Dakar")
class DatesEtEtatsAbonnementTests(SimpleTestCase):
    def setUp(self):
        self.parametres = ParametresAbonnement(
            pk=1,
            essai_active=True,
            duree_essai_jours=30,
            regle_expiration=RegleExpirationAbonnement.DELAI_GRACE,
            duree_grace_jours=3,
            seuil_expiration_jours=7,
            renouvellement_anticipe_autorise=True,
        )

        lecture_parametres = patch(
            "credit.abonnement_services.lire_parametres_abonnement",
            return_value=self.parametres,
        )
        self.addCleanup(lecture_parametres.stop)
        lecture_parametres.start()

        self.debut = datetime(
            2026,
            1,
            31,
            10,
            0,
            tzinfo=datetime_timezone.utc,
        )

    def _periode(self, type_offre=TypeOffreAbonnement.MENSUELLE):
        echeance, fin_grace = calculer_dates_abonnement(
            type_offre,
            self.debut,
        )

        return Abonnement(
            type_offre_applique=type_offre,
            debut_le=self.debut,
            echeance_le=echeance,
            fin_grace_le=fin_grace,
        )

    def test_mensuel_fin_de_mois(self):
        echeance = ajouter_mois_calendaires(self.debut, 1)

        self.assertEqual(
            echeance,
            datetime(
                2026,
                2,
                28,
                10,
                0,
                tzinfo=datetime_timezone.utc,
            ),
        )

    def test_annuel_depuis_un_29_fevrier(self):
        debut = datetime(
            2024,
            2,
            29,
            10,
            0,
            tzinfo=datetime_timezone.utc,
        )

        echeance = ajouter_mois_calendaires(debut, 12)

        self.assertEqual(
            echeance,
            datetime(
                2025,
                2,
                28,
                10,
                0,
                tzinfo=datetime_timezone.utc,
            ),
        )

    def test_essai_et_grace(self):
        echeance, fin_grace = calculer_dates_abonnement(
            TypeOffreAbonnement.ESSAI,
            self.debut,
        )

        self.assertEqual(
            echeance,
            self.debut + timedelta(days=30),
        )
        self.assertEqual(
            fin_grace,
            echeance + timedelta(days=3),
        )

    def test_type_offre_inconnu_refuse(self):
        with self.assertRaises(ValidationError):
            calculer_dates_abonnement(
                "offre_inconnue",
                self.debut,
            )

    def test_date_sans_fuseau_refusee(self):
        with self.assertRaises(ValidationError):
            calculer_dates_abonnement(
                TypeOffreAbonnement.MENSUELLE,
                datetime(2026, 1, 31, 10, 0),
            )

    def test_nombre_mois_invalide_refuse(self):
        for valeur in (0, -1, True, 1.5):
            with self.subTest(valeur=valeur):
                with self.assertRaises(ValidationError):
                    ajouter_mois_calendaires(
                        self.debut,
                        valeur,
                    )

    def test_periode_a_venir(self):
        periode = self._periode()

        self.assertEqual(
            etat_abonnement(
                periode,
                self.debut - timedelta(seconds=1),
            ),
            "a_venir",
        )

    def test_periode_active_au_debut(self):
        periode = self._periode()

        self.assertEqual(
            etat_abonnement(periode, self.debut),
            "actif",
        )

    def test_seuil_expiration_exact(self):
        periode = self._periode()
        seuil = periode.echeance_le - timedelta(days=7)

        self.assertEqual(
            etat_abonnement(
                periode,
                seuil - timedelta(seconds=1),
            ),
            "actif",
        )
        self.assertEqual(
            etat_abonnement(periode, seuil),
            "expire_bientot",
        )

    def test_grace_a_lecheance_exacte(self):
        periode = self._periode()

        self.assertEqual(
            etat_abonnement(
                periode,
                periode.echeance_le,
            ),
            "grace",
        )

    def test_expiration_a_la_fin_de_grace(self):
        periode = self._periode()

        self.assertEqual(
            etat_abonnement(
                periode,
                periode.fin_grace_le - timedelta(seconds=1),
            ),
            "grace",
        )
        self.assertEqual(
            etat_abonnement(
                periode,
                periode.fin_grace_le,
            ),
            "expire",
        )

    def test_essai_proche_de_lecheance(self):
        periode = self._periode(TypeOffreAbonnement.ESSAI)
        maintenant = periode.echeance_le - timedelta(days=2)

        self.assertEqual(
            etat_abonnement(periode, maintenant),
            "essai",
        )
        self.assertTrue(
            abonnement_expire_bientot(
                periode,
                maintenant,
            ),
        )
        self.assertFalse(
            abonnement_expire_bientot(
                periode,
                periode.echeance_le,
            ),
        )

    def test_periode_annulee(self):
        periode = self._periode()
        periode.annule_le = self.debut
        periode.motif_annulation = "Annulation de test."

        self.assertEqual(
            etat_abonnement(periode, self.debut),
            "annule",
        )
        self.assertFalse(
            abonnement_expire_bientot(
                periode,
                periode.echeance_le - timedelta(days=1),
            ),
        )

    def test_durees_configurees_sans_lecture_en_base(self):
        self.parametres.duree_essai_jours = 14
        self.parametres.duree_grace_jours = 5

        with patch(
            "credit.abonnement_services.lire_parametres_abonnement",
            side_effect=AssertionError(
                "Les paramètres ont déjà été fournis."
            ),
        ):
            echeance, fin_grace = calculer_dates_abonnement(
                TypeOffreAbonnement.ESSAI,
                self.debut,
                parametres=self.parametres,
            )

        self.assertEqual(
            echeance,
            self.debut + timedelta(days=14),
        )
        self.assertEqual(
            fin_grace,
            echeance + timedelta(days=5),
        )

    def test_lecture_seule_sans_grace(self):
        self.parametres.regle_expiration = (
            RegleExpirationAbonnement.LECTURE_SEULE
        )

        periode = self._periode()

        self.assertEqual(
            periode.fin_grace_le,
            periode.echeance_le,
        )
        self.assertEqual(
            etat_abonnement(
                periode,
                periode.echeance_le,
            ),
            "expire",
        )

    def test_seuil_expiration_configurable(self):
        self.parametres.seuil_expiration_jours = 4
        periode = self._periode()

        avant_seuil = periode.echeance_le - timedelta(days=5)
        au_seuil = periode.echeance_le - timedelta(days=4)

        self.assertEqual(
            etat_abonnement(periode, avant_seuil),
            "actif",
        )
        self.assertFalse(
            abonnement_expire_bientot(
                periode,
                avant_seuil,
            ),
        )

        self.assertEqual(
            etat_abonnement(periode, au_seuil),
            "expire_bientot",
        )
        self.assertTrue(
            abonnement_expire_bientot(
                periode,
                au_seuil,
            ),
        )


# ==================================================
# TESTS D'ATTRIBUTION DANS LA BASE DE TEST
# ==================================================
@override_settings(USE_TZ=True, TIME_ZONE="Africa/Dakar")
class AttributionEssaiTests(TestCase):
    def setUp(self):
        self.parametres, _ = (
            ParametresAbonnement.objects.get_or_create(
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

        self.debut = timezone.now() - timedelta(minutes=1)

        self.utilisateur = get_user_model().objects.create_user(
            username="proprietaire_test_abonnement",
            password=None,
            is_active=True,
            is_staff=False,
            is_superuser=False,
        )

        self.proprietaire = Proprietaire.objects.create(
            utilisateur=self.utilisateur,
            nom="Propriétaire de test",
            email="abonnement-test@example.com",
            email_verifie_le=self.debut,
            actif=True,
        )

        # auto_now_add impose la date de création réelle.
        # Le test fixe ensuite une date d'inscription connue.
        Proprietaire.objects.filter(
            pk=self.proprietaire.pk,
        ).update(cree_le=self.debut)

        self.proprietaire.refresh_from_db()

        self.offre = OffreAbonnement.objects.create(
            code="essai",
            nom="Essai gratuit",
            type_offre=TypeOffreAbonnement.ESSAI,
            prix=Decimal("0"),
            active=True,
        )

    def _attribuer(self, debut_le=None):
        return attribuer_essai_gratuit(
            proprietaire_id=self.proprietaire.pk,
            debut_le=self.debut if debut_le is None else debut_le,
        )

    def _attribuer_depuis_inscription(self):
        return attribuer_essai_gratuit(
            proprietaire_id=self.proprietaire.pk,
        )

    def _fixer_inscription(self, date):
        Proprietaire.objects.filter(
            pk=self.proprietaire.pk,
        ).update(cree_le=date)
        self.proprietaire.refresh_from_db()

    # --------------------------------------------------
    # Tests existants adaptés à la date d'inscription
    # --------------------------------------------------
    def test_creation_essai(self):
        abonnement, cree = self._attribuer()

        self.assertTrue(cree)
        self.assertEqual(
            abonnement.proprietaire_id,
            self.proprietaire.pk,
        )
        self.assertEqual(
            abonnement.prix_applique,
            Decimal("0"),
        )
        self.assertEqual(
            abonnement.debut_le,
            self.proprietaire.cree_le,
        )
        self.assertEqual(
            abonnement.echeance_le,
            self.debut + timedelta(days=30),
        )
        self.assertEqual(
            abonnement.fin_grace_le,
            self.debut + timedelta(days=33),
        )
        self.assertEqual(Abonnement.objects.count(), 1)

    def test_second_appel_ne_prolonge_pas_lessai(self):
        premier, premiere_creation = self._attribuer()

        second, seconde_creation = self._attribuer(
            debut_le=timezone.now() - timedelta(seconds=1),
        )

        self.assertTrue(premiere_creation)
        self.assertFalse(seconde_creation)
        self.assertEqual(premier.pk, second.pk)
        self.assertEqual(premier.debut_le, second.debut_le)
        self.assertEqual(premier.echeance_le, second.echeance_le)
        self.assertEqual(Abonnement.objects.count(), 1)

    def test_essai_annule_non_recree(self):
        premier, _ = self._attribuer()

        premier.annule_le = timezone.now()
        premier.motif_annulation = "Annulation de test."
        premier.save(
            update_fields=[
                "annule_le",
                "motif_annulation",
            ],
        )

        second, cree = self._attribuer()

        self.assertFalse(cree)
        self.assertEqual(premier.pk, second.pk)
        self.assertIsNotNone(second.annule_le)
        self.assertEqual(Abonnement.objects.count(), 1)

    def test_espace_suspendu_refuse(self):
        self.proprietaire.actif = False
        self.proprietaire.save(update_fields=["actif"])

        with self.assertRaises(ValidationError):
            self._attribuer()

        self.assertEqual(Abonnement.objects.count(), 0)

    def test_email_non_verifie_refuse(self):
        self.proprietaire.email_verifie_le = None
        self.proprietaire.save(
            update_fields=["email_verifie_le"],
        )

        with self.assertRaises(ValidationError):
            self._attribuer()

        self.assertEqual(Abonnement.objects.count(), 0)

    def test_compte_inactif_refuse(self):
        self.utilisateur.is_active = False
        self.utilisateur.save(update_fields=["is_active"])

        with self.assertRaises(ValidationError):
            self._attribuer()

        self.assertEqual(Abonnement.objects.count(), 0)

    def test_offre_desactivee_refusee(self):
        self.offre.active = False
        self.offre.save(update_fields=["active"])

        with self.assertRaises(ValidationError):
            self._attribuer()

        self.assertEqual(Abonnement.objects.count(), 0)

    def test_date_future_refusee(self):
        with self.assertRaises(ValidationError):
            self._attribuer(
                debut_le=timezone.now() + timedelta(days=1),
            )

        self.assertEqual(Abonnement.objects.count(), 0)

    def test_historique_payant_empeche_lessai_initial(self):
        offre_payante = OffreAbonnement.objects.create(
            code="mensuelle",
            nom="Mensuelle",
            type_offre=TypeOffreAbonnement.MENSUELLE,
            prix=Decimal("3000"),
            active=True,
        )

        echeance, fin_grace = calculer_dates_abonnement(
            TypeOffreAbonnement.MENSUELLE,
            self.debut,
        )

        Abonnement.objects.create(
            proprietaire=self.proprietaire,
            offre=offre_payante,
            nom_offre_applique=offre_payante.nom,
            type_offre_applique=offre_payante.type_offre,
            prix_applique=offre_payante.prix,
            debut_le=self.debut,
            echeance_le=echeance,
            fin_grace_le=fin_grace,
        )

        with self.assertRaises(ValidationError):
            self._attribuer()

        self.assertEqual(Abonnement.objects.count(), 1)
        self.assertFalse(
            Abonnement.objects.filter(
                type_offre_applique=TypeOffreAbonnement.ESSAI,
            ).exists(),
        )

    def test_essai_desactive_refuse(self):
        self.parametres.essai_active = False
        self.parametres.save(
            update_fields=["essai_active"],
        )

        with self.assertRaisesMessage(
            ValidationError,
            "La période d'essai est actuellement désactivée.",
        ):
            self._attribuer()

        self.assertEqual(Abonnement.objects.count(), 0)

    def test_attribution_utilise_les_durees_configurees(self):
        self.parametres.duree_essai_jours = 14
        self.parametres.duree_grace_jours = 5
        self.parametres.save(
            update_fields=[
                "duree_essai_jours",
                "duree_grace_jours",
            ],
        )

        abonnement, cree = self._attribuer()

        self.assertTrue(cree)
        self.assertEqual(
            abonnement.echeance_le,
            self.debut + timedelta(days=14),
        )
        self.assertEqual(
            abonnement.fin_grace_le,
            self.debut + timedelta(days=19),
        )

    def test_attribution_sans_grace(self):
        self.parametres.regle_expiration = (
            RegleExpirationAbonnement.LECTURE_SEULE
        )
        self.parametres.save(
            update_fields=["regle_expiration"],
        )

        abonnement, cree = self._attribuer()

        self.assertTrue(cree)
        self.assertEqual(
            abonnement.fin_grace_le,
            abonnement.echeance_le,
        )

    def test_modification_parametres_ne_change_pas_lessai_existant(self):
        premier, _ = self._attribuer()

        debut_initial = premier.debut_le
        echeance_initiale = premier.echeance_le
        fin_grace_initiale = premier.fin_grace_le

        self.parametres.essai_active = False
        self.parametres.duree_essai_jours = 14
        self.parametres.regle_expiration = (
            RegleExpirationAbonnement.LECTURE_SEULE
        )
        self.parametres.save(
            update_fields=[
                "essai_active",
                "duree_essai_jours",
                "regle_expiration",
            ],
        )

        second, cree = self._attribuer()
        second.refresh_from_db()

        self.assertFalse(cree)
        self.assertEqual(second.pk, premier.pk)
        self.assertEqual(second.debut_le, debut_initial)
        self.assertEqual(second.echeance_le, echeance_initiale)
        self.assertEqual(second.fin_grace_le, fin_grace_initiale)
        self.assertEqual(Abonnement.objects.count(), 1)

        self.assertEqual(
            etat_abonnement(
                second,
                echeance_initiale,
            ),
            "grace",
        )

    def test_configuration_absente_refuse_sans_creation_implicite(self):
        self.parametres.delete()

        with self.assertRaisesMessage(
            ValidationError,
            "Les paramètres des abonnements ne sont pas initialisés.",
        ):
            self._attribuer()

        self.assertEqual(Abonnement.objects.count(), 0)
        self.assertFalse(
            ParametresAbonnement.objects.exists(),
        )

    # --------------------------------------------------
    # Nouveaux tests : essai depuis l'inscription
    # --------------------------------------------------
    def test_attribution_sans_date_utilise_inscription(self):
        inscription_avant = self.proprietaire.cree_le

        abonnement, cree = self._attribuer_depuis_inscription()

        self.assertTrue(cree)
        self.assertEqual(
            abonnement.debut_le,
            inscription_avant,
        )
        self.assertEqual(
            abonnement.echeance_le,
            inscription_avant + timedelta(days=30),
        )

        self.proprietaire.refresh_from_db()
        self.assertEqual(
            self.proprietaire.cree_le,
            inscription_avant,
        )

    def test_date_exterieure_ne_deplace_pas_premier_essai(self):
        date_exterieure = self.debut - timedelta(days=1)

        with self.assertRaises(ValidationError) as erreur:
            self._attribuer(
                debut_le=date_exterieure,
            )

        self.assertEqual(
            erreur.exception.code,
            "debut_essai_inscription",
        )
        self.assertEqual(Abonnement.objects.count(), 0)

    def test_verification_tardive_ne_redonne_pas_trente_jours(self):
        maintenant = timezone.now()
        inscription = maintenant - timedelta(days=5)

        self._fixer_inscription(inscription)

        Proprietaire.objects.filter(
            pk=self.proprietaire.pk,
        ).update(email_verifie_le=maintenant)

        self.proprietaire.refresh_from_db()

        abonnement, cree = self._attribuer_depuis_inscription()

        self.assertTrue(cree)
        self.assertEqual(abonnement.debut_le, inscription)
        self.assertEqual(
            abonnement.echeance_le,
            inscription + timedelta(days=30),
        )
        self.assertEqual(
            abonnement.echeance_le - maintenant,
            timedelta(days=25),
        )
        self.assertTrue(
            ecriture_metier_autorisee(
                self.proprietaire,
                maintenant=maintenant,
            ),
        )

    def test_inscription_ancienne_ne_recommence_pas_lessai(self):
        maintenant = timezone.now()
        inscription = maintenant - timedelta(days=40)

        self._fixer_inscription(inscription)

        abonnement, cree = self._attribuer_depuis_inscription()

        self.assertTrue(cree)
        self.assertEqual(abonnement.debut_le, inscription)
        self.assertEqual(
            abonnement.echeance_le,
            inscription + timedelta(days=30),
        )
        self.assertEqual(
            etat_abonnement(
                abonnement,
                maintenant,
                parametres=self.parametres,
            ),
            "expire",
        )
        self.assertTrue(
            ecriture_metier_autorisee(
                self.proprietaire,
                maintenant=maintenant,
            ),
        )

    def test_ecritures_autorisees_en_essai_avec_ou_sans_debug(self):
        for debug in (True, False):
            with self.subTest(DEBUG=debug):
                with override_settings(DEBUG=debug):
                    abonnement, _ = (
                        self._attribuer_depuis_inscription()
                    )

                    instant_essai = (
                        abonnement.debut_le + timedelta(days=1)
                    )

                    self.assertEqual(
                        etat_abonnement(
                            abonnement,
                            instant_essai,
                            parametres=self.parametres,
                        ),
                        "essai",
                    )
                    self.assertTrue(
                        ecriture_metier_autorisee(
                            self.proprietaire,
                            maintenant=instant_essai,
                        ),
                    )

        self.assertEqual(Abonnement.objects.count(), 1)

    def test_ecriture_autorisee_aux_limites_de_lessai_et_de_la_grace(self):
        abonnement, _ = self._attribuer_depuis_inscription()

        self.assertTrue(
            ecriture_metier_autorisee(
                self.proprietaire,
                maintenant=(
                    abonnement.debut_le - timedelta(seconds=1)
                ),
            ),
        )
        self.assertTrue(
            ecriture_metier_autorisee(
                self.proprietaire,
                maintenant=abonnement.debut_le,
            ),
        )
        self.assertTrue(
            ecriture_metier_autorisee(
                self.proprietaire,
                maintenant=(
                    abonnement.echeance_le - timedelta(seconds=1)
                ),
            ),
        )
        self.assertTrue(
            ecriture_metier_autorisee(
                self.proprietaire,
                maintenant=abonnement.echeance_le,
            ),
        )
        self.assertTrue(
            ecriture_metier_autorisee(
                self.proprietaire,
                maintenant=(
                    abonnement.fin_grace_le - timedelta(seconds=1)
                ),
            ),
        )
        self.assertTrue(
            ecriture_metier_autorisee(
                self.proprietaire,
                maintenant=abonnement.fin_grace_le,
            ),
        )

    def test_inscription_future_refusee_sans_attribution(self):
        inscription_future = (
            timezone.now() + timedelta(days=1)
        )

        self._fixer_inscription(inscription_future)

        with self.assertRaises(ValidationError) as erreur:
            self._attribuer_depuis_inscription()

        self.assertEqual(
            erreur.exception.code,
            "inscription_future",
        )
        self.assertEqual(Abonnement.objects.count(), 0)