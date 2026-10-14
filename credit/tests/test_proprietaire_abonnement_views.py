from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from credit.models import (
    Abonnement,
    OffreAbonnement,
    ParametresAbonnement,
    Proprietaire,
    TypeOffreAbonnement,
)
from credit.views import PREUVE_CONNEXION


@override_settings(USE_TZ=True, TIME_ZONE="Africa/Dakar")
class ProprietaireAbonnementViewsTests(TestCase):
    def setUp(self):
        self.maintenant = timezone.now()

        self.utilisateur = get_user_model().objects.create_user(
            username="consultation_abonnement",
            password=None,
        )

        self.proprietaire = Proprietaire.objects.create(
            utilisateur=self.utilisateur,
            nom="Propriétaire abonnement",
            email="consultation-abo@example.com",
            email_verifie_le=self.maintenant - timedelta(days=1),
            actif=True,
        )

        autre_utilisateur = get_user_model().objects.create_user(
            username="autre_consultation_abonnement",
            password=None,
        )

        self.autre = Proprietaire.objects.create(
            utilisateur=autre_utilisateur,
            nom="Autre propriétaire",
            email="autre-consultation-abo@example.com",
            email_verifie_le=self.maintenant - timedelta(days=1),
            actif=True,
        )

        self.parametres = ParametresAbonnement.objects.create(
            pk=1,
        )

        self.offre = OffreAbonnement.objects.create(
            code="mensuelle-consultation-test",
            nom="Mensuelle de test",
            type_offre=TypeOffreAbonnement.MENSUELLE,
            prix=Decimal("3000"),
        )

        self.offre_essai = OffreAbonnement.objects.create(
            code="essai-consultation-test",
            nom="Essai de test",
            type_offre=TypeOffreAbonnement.ESSAI,
            prix=Decimal("0"),
        )

        self.url = reverse(
            "proprietaire_abonnement:detail",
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

    def _periode(self, etat="actif", proprietaire=None):
        proprietaire = proprietaire or self.proprietaire
        offre = self.offre_essai if etat == "essai" else self.offre

        valeurs = {
            "debut_le": self.maintenant - timedelta(days=1),
            "echeance_le": self.maintenant + timedelta(days=29),
            "fin_grace_le": self.maintenant + timedelta(days=32),
        }

        if etat == "grace":
            valeurs.update(
                debut_le=self.maintenant - timedelta(days=31),
                echeance_le=self.maintenant - timedelta(days=1),
                fin_grace_le=self.maintenant + timedelta(days=2),
            )
        elif etat == "expire":
            valeurs.update(
                debut_le=self.maintenant - timedelta(days=40),
                echeance_le=self.maintenant - timedelta(days=10),
                fin_grace_le=self.maintenant - timedelta(days=7),
            )
        elif etat == "a_venir":
            valeurs.update(
                debut_le=self.maintenant + timedelta(days=1),
                echeance_le=self.maintenant + timedelta(days=31),
                fin_grace_le=self.maintenant + timedelta(days=34),
            )
        elif etat == "annule":
            valeurs.update(
                annule_le=self.maintenant - timedelta(minutes=1),
                motif_annulation="Annulation de test",
            )

        return Abonnement.objects.create(
            proprietaire=proprietaire,
            offre=offre,
            nom_offre_applique=offre.nom,
            type_offre_applique=offre.type_offre,
            prix_applique=offre.prix,
            **valeurs,
        )

    def _etat_base(self):
        return [
            list(modele.objects.order_by("pk").values())
            for modele in (
                Proprietaire,
                Abonnement,
                OffreAbonnement,
                ParametresAbonnement,
            )
        ]

    def _verifier_etat(self, etat, *, autorise):
        periode = self._periode(etat)
        avant = self._etat_base()

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["periode_selectionnee"]["etat"],
            etat,
        )
        self.assertEqual(
            response.context["periode_selectionnee"]["abonnement"].pk,
            periode.pk,
        )
        self.assertIs(
            response.context["ecritures_autorisees"],
            autorise,
        )
        self.assertEqual(self._etat_base(), avant)

    def test_sans_abonnement_ne_cree_aucune_periode(self):
        avant = self._etat_base()

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(
            response.context["periode_selectionnee"],
        )
        self.assertContains(
            response,
            "Aucune période d’abonnement n’est enregistrée.",
        )
        self.assertEqual(self._etat_base(), avant)

    def test_essai_consultable(self):
        self._verifier_etat("essai", autorise=True)

    def test_actif_consultable(self):
        self._verifier_etat("actif", autorise=True)

    def test_grace_consultable(self):
        self._verifier_etat("grace", autorise=True)

    def test_expire_consultable(self):
        self._verifier_etat("expire", autorise=False)

    def test_annule_consultable(self):
        self._verifier_etat("annule", autorise=False)

    def test_futur_consultable(self):
        self._verifier_etat("a_venir", autorise=False)

    def test_periode_en_cours_prioritaire_sur_future(self):
        active = self._periode("actif")
        self._periode("a_venir")

        response = self.client.get(self.url)

        self.assertEqual(
            response.context["periode_selectionnee"]["abonnement"].pk,
            active.pk,
        )

    def test_historique_etranger_inaccessible(self):
        propre = self._periode("actif")
        etrangere = self._periode("actif", self.autre)

        etrangere.nom_offre_applique = "OFFRE-ETRANGERE-CONFIDENTIELLE"
        etrangere.save(update_fields=["nom_offre_applique"])

        response = self.client.get(
            self.url,
            {"proprietaire_id": self.autre.pk},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [
                ligne["abonnement"].pk
                for ligne in response.context["historique"]
            ],
            [propre.pk],
        )
        self.assertNotContains(
            response,
            "OFFRE-ETRANGERE-CONFIDENTIELLE",
        )

    def test_absence_preuve_refuse_consultation(self):
        self._periode()
        session = self.client.session
        session.pop(PREUVE_CONNEXION, None)
        session.save()
        avant = self._etat_base()

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 403)
        self.assertEqual(self._etat_base(), avant)

    def test_anonyme_redirige_vers_connexion(self):
        self.client.logout()

        response = self.client.get(self.url)

        self.assertRedirects(
            response,
            f"{reverse('credit:connexion')}?next={self.url}",
            fetch_redirect_response=False,
        )

    def test_methodes_ecriture_refusees_sans_mutation(self):
        self._periode()
        avant = self._etat_base()

        for methode in ("post", "put", "patch", "delete"):
            with self.subTest(methode=methode):
                response = getattr(self.client, methode)(
                    self.url,
                    {"debut_le": "2099-01-01"},
                )
                self.assertEqual(response.status_code, 405)

        self.assertEqual(self._etat_base(), avant)

    def test_pagination_et_numeros_invalides(self):
        for _ in range(21):
            self._periode("expire")

        avant = self._etat_base()

        response = self.client.get(self.url, {"page": 1})
        self.assertEqual(len(response.context["historique"]), 20)

        response = self.client.get(self.url, {"page": 2})
        self.assertEqual(len(response.context["historique"]), 1)

        for numero in ("invalide", "9999"):
            with self.subTest(page=numero):
                response = self.client.get(
                    self.url,
                    {"page": numero},
                )
                self.assertEqual(response.status_code, 200)

        self.assertEqual(self._etat_base(), avant)

    def test_conditions_historiques_preservees_si_offre_change(self):
        periode = self._periode()

        self.offre.nom = "NOUVEAU-NOM-OFFRE"
        self.offre.prix = Decimal("9000")
        self.offre.save(update_fields=["nom", "prix"])

        response = self.client.get(self.url)

        self.assertContains(response, "Mensuelle de test")
        self.assertNotContains(response, "NOUVEAU-NOM-OFFRE")

        periode.refresh_from_db()
        self.assertEqual(periode.prix_applique, Decimal("3000"))