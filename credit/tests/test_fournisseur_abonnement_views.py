from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from credit.models import (
    Abonnement,
    Fournisseur,
    OffreAbonnement,
    Proprietaire,
    TypeOffreAbonnement,
)
from credit.views import PREUVE_CONNEXION


class FournisseurAbonnementViewsTests(TestCase):
    def setUp(self):
        self.maintenant = timezone.now()

        self.utilisateur = (
            get_user_model().objects.create_user(
                username="proprietaire_test_fournisseurs_abonnement",
                password=None,
                is_active=True,
                is_staff=False,
                is_superuser=False,
            )
        )

        self.proprietaire = Proprietaire.objects.create(
            utilisateur=self.utilisateur,
            nom="Propriétaire principal",
            email="fournisseurs-abonnement@example.com",
            email_verifie_le=(
                self.maintenant - timedelta(days=1)
            ),
            actif=True,
        )

        self.fournisseur_metier = Fournisseur.objects.create(
            proprietaire=self.proprietaire,
            nom="Fournisseur principal",
            telephone="771234567",
            adresse="Dakar",
            note_interne="Fiche initiale",
            actif=True,
        )

        self.offre = OffreAbonnement.objects.create(
            code="mensuelle",
            nom="Mensuelle",
            type_offre=TypeOffreAbonnement.MENSUELLE,
            prix=Decimal("3000"),
            active=True,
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

    def _donnees(self):
        return {
            "nom": "Fournisseur modifié",
            "telephone": "772345678",
            "adresse": "Thiès",
            "note_interne": "Fiche modifiée",
        }

    def _periode(self, etat="actif"):
        debut = self.maintenant - timedelta(days=10)
        echeance = self.maintenant + timedelta(days=20)
        fin_grace = echeance + timedelta(days=3)
        annule_le = None

        if etat == "expire":
            debut = self.maintenant - timedelta(days=40)
            echeance = self.maintenant - timedelta(days=10)
            fin_grace = self.maintenant - timedelta(days=7)

        elif etat == "futur":
            debut = self.maintenant + timedelta(days=1)
            echeance = self.maintenant + timedelta(days=31)
            fin_grace = self.maintenant + timedelta(days=34)

        elif etat == "grace":
            debut = self.maintenant - timedelta(days=31)
            echeance = self.maintenant - timedelta(days=1)
            fin_grace = self.maintenant + timedelta(days=2)

        elif etat == "annule":
            annule_le = self.maintenant - timedelta(minutes=1)

        return Abonnement.objects.create(
            proprietaire=self.proprietaire,
            offre=self.offre,
            nom_offre_applique=self.offre.nom,
            type_offre_applique=self.offre.type_offre,
            prix_applique=self.offre.prix,
            debut_le=debut,
            echeance_le=echeance,
            fin_grace_le=fin_grace,
            annule_le=annule_le,
            motif_annulation=(
                "Annulation de test."
                if annule_le is not None
                else ""
            ),
        )

    def _urls_ecriture(self):
        return [
            reverse("credit:fournisseur_creer"),
            reverse(
                "credit:fournisseur_modifier",
                kwargs={"pk": self.fournisseur_metier.pk},
            ),
            reverse(
                "credit:fournisseur_desactiver",
                kwargs={"pk": self.fournisseur_metier.pk},
            ),
        ]

    def _verifier_ecritures_refusees(self):
        avant = list(
            Fournisseur.objects.order_by("pk").values()
        )

        for url in self._urls_ecriture():
            for methode in ("get", "post"):
                with self.subTest(
                    url=url,
                    methode=methode,
                ):
                    if methode == "get":
                        response = self.client.get(url)
                    else:
                        response = self.client.post(
                            url,
                            self._donnees(),
                        )

                    self.assertEqual(
                        response.status_code,
                        403,
                    )

                    self.assertEqual(
                        list(
                            Fournisseur.objects
                            .order_by("pk")
                            .values()
                        ),
                        avant,
                    )

    def _verifier_ecritures_non_bloquees(self):
        # Politique actuelle : l'abonnement ne bloque plus les ecritures.
        for url in self._urls_ecriture():
            for methode in ("get", "post"):
                with self.subTest(url=url, methode=methode):
                    if methode == "get":
                        response = self.client.get(url)
                    else:
                        response = self.client.post(url, self._donnees())
                    self.assertNotEqual(response.status_code, 403)

    def test_sans_abonnement_ecritures_autorisees(self):
        self._verifier_ecritures_non_bloquees()

    def test_abonnement_expire_ecritures_autorisees(self):
        self._periode("expire")
        self._verifier_ecritures_non_bloquees()

    def test_abonnement_futur_ecritures_autorisees(self):
        self._periode("futur")
        self._verifier_ecritures_non_bloquees()

    def test_abonnement_annule_ecritures_autorisees(self):
        self._periode("annule")
        self._verifier_ecritures_non_bloquees()

    def test_abonnement_actif_autorise_les_trois_operations(self):
        self._periode()

        response = self.client.post(
            reverse("credit:fournisseur_creer"),
            self._donnees(),
        )

        nouveau = Fournisseur.objects.get(
            proprietaire=self.proprietaire,
            nom="Fournisseur modifié",
        )

        self.assertRedirects(
            response,
            reverse(
                "credit:fournisseur_detail",
                kwargs={"pk": nouveau.pk},
            ),
            fetch_redirect_response=False,
        )
        self.assertEqual(Fournisseur.objects.count(), 2)

        response = self.client.post(
            reverse(
                "credit:fournisseur_modifier",
                kwargs={"pk": self.fournisseur_metier.pk},
            ),
            self._donnees(),
        )

        self.assertEqual(response.status_code, 302)

        self.fournisseur_metier.refresh_from_db()

        self.assertEqual(
            self.fournisseur_metier.nom,
            "Fournisseur modifié",
        )
        self.assertEqual(
            self.fournisseur_metier.proprietaire_id,
            self.proprietaire.pk,
        )
        self.assertTrue(self.fournisseur_metier.actif)

        response = self.client.post(
            reverse(
                "credit:fournisseur_desactiver",
                kwargs={"pk": self.fournisseur_metier.pk},
            ),
        )

        self.assertEqual(response.status_code, 302)

        self.fournisseur_metier.refresh_from_db()

        self.assertFalse(self.fournisseur_metier.actif)
        self.assertEqual(Fournisseur.objects.count(), 2)

    def test_grace_autorise_creation(self):
        self._periode("grace")

        response = self.client.post(
            reverse("credit:fournisseur_creer"),
            self._donnees(),
        )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            Fournisseur.objects.filter(
                proprietaire=self.proprietaire,
                nom="Fournisseur modifié",
            ).exists()
        )

    def test_abonnement_expire_conserve_les_consultations(self):
        self._periode("expire")

        urls = [
            reverse("credit:fournisseur_liste"),
            reverse(
                "credit:fournisseur_detail",
                kwargs={"pk": self.fournisseur_metier.pk},
            ),
            reverse("credit:fournisseur_suggestions"),
        ]

        for url in urls:
            with self.subTest(url=url):
                response = self.client.get(
                    url,
                    {"q": "principal"},
                )

                self.assertEqual(
                    response.status_code,
                    200,
                )

        response = self.client.get(
            reverse("credit:fournisseur_suggestions"),
            {"q": "principal"},
        )

        self.assertEqual(
            response.json(),
            {"suggestions": ["Fournisseur principal"]},
        )

    def test_abonnement_actif_ne_donne_pas_acces_aux_fournisseurs_etrangers(self):
        self._periode()

        autre_utilisateur = (
            get_user_model().objects.create_user(
                username="autre_proprietaire_fournisseurs_abonnement",
                password=None,
            )
        )

        autre_proprietaire = Proprietaire.objects.create(
            utilisateur=autre_utilisateur,
            nom="Autre propriétaire",
        )

        fournisseur_etranger = Fournisseur.objects.create(
            proprietaire=autre_proprietaire,
            nom="Fournisseur étranger",
            telephone="773456789",
        )

        avant = (
            Fournisseur.objects
            .values()
            .get(pk=fournisseur_etranger.pk)
        )

        for nom_route in (
            "credit:fournisseur_detail",
            "credit:fournisseur_modifier",
            "credit:fournisseur_desactiver",
        ):
            url = reverse(
                nom_route,
                kwargs={"pk": fournisseur_etranger.pk},
            )

            response = self.client.get(url)
            self.assertEqual(response.status_code, 404)

            if nom_route != "credit:fournisseur_detail":
                response = self.client.post(
                    url,
                    self._donnees(),
                )
                self.assertEqual(response.status_code, 404)

        self.assertEqual(
            Fournisseur.objects.values().get(
                pk=fournisseur_etranger.pk,
            ),
            avant,
        )

    def test_abonnement_actif_ne_remplace_pas_preuve_connexion(self):
        self._periode()

        session = self.client.session
        session.pop(PREUVE_CONNEXION, None)
        session.save()

        self._verifier_ecritures_refusees()

        response = self.client.get(
            reverse("credit:fournisseur_liste"),
        )

        self.assertEqual(response.status_code, 403)