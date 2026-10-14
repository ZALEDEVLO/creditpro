from datetime import timedelta
from decimal import Decimal
from io import BytesIO
from zipfile import ZipFile

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from credit.models import (
    Abonnement,
    Client,
    Dette,
    DetteFournisseur,
    Fournisseur,
    OffreAbonnement,
    Proprietaire,
    TypeOffreAbonnement,
)
from credit.views import PREUVE_CONNEXION


@override_settings(USE_TZ=True, TIME_ZONE="Africa/Dakar")
class DettesAbonnementViewsTests(TestCase):
    def setUp(self):
        self.maintenant = timezone.now()

        self.utilisateur = (
            get_user_model().objects.create_user(
                username="proprietaire_test_dettes_abonnement",
                password=None,
                is_active=True,
                is_staff=False,
                is_superuser=False,
            )
        )

        self.proprietaire = Proprietaire.objects.create(
            utilisateur=self.utilisateur,
            nom="Propriétaire principal",
            email="dettes-abonnement@example.com",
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

        self.cas = [
            {
                "relation": "client",
                "modele_fiche": Client,
                "modele_dette": Dette,
                "creation": "credit:dette_creer",
                "liste": "credit:dette_liste",
                "detail": "credit:dette_detail",
                "word": "credit:dette_telecharger_word",
            },
            {
                "relation": "fournisseur",
                "modele_fiche": Fournisseur,
                "modele_dette": DetteFournisseur,
                "creation": "credit:dette_fournisseur_creer",
                "liste": "credit:dette_fournisseur_liste",
                "detail": "credit:dette_fournisseur_detail",
                "word": "credit:dette_fournisseur_word",
            },
        ]

        for cas in self.cas:
            fiche = cas["modele_fiche"].objects.create(
                proprietaire=self.proprietaire,
                nom=f"Fiche {cas['relation']}",
                telephone="771234567",
                adresse="Dakar",
                actif=True,
            )

            cas["fiche"] = fiche
            cas["dette"] = self._creer_dette(cas, fiche)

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

    def _creer_dette(self, cas, fiche):
        return cas["modele_dette"].objects.create(
            **{
                cas["relation"]: fiche,
                "date": timezone.localdate(),
                "montant": Decimal("150000"),
                "description": "Marchandises à crédit",
                "note_interne": "Dette initiale",
            }
        )

    def _donnees(self, cas, fiche=None):
        if fiche is None:
            fiche = cas["fiche"]

        return {
            cas["relation"]: str(fiche.pk),
            "date": timezone.localdate().isoformat(),
            "montant": "25000",
            "description": "Nouvelle dette",
            "note_interne": "Création de test",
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

    def _etat_dettes(self):
        return [
            list(
                cas["modele_dette"].objects
                .order_by("pk")
                .values()
            )
            for cas in self.cas
        ]

    def _verifier_creations_refusees(self):
        avant = self._etat_dettes()

        for cas in self.cas:
            url = reverse(cas["creation"])

            for methode in ("get", "post"):
                with self.subTest(
                    relation=cas["relation"],
                    methode=methode,
                ):
                    if methode == "get":
                        response = self.client.get(url)
                    else:
                        response = self.client.post(
                            url,
                            self._donnees(cas),
                        )

                    self.assertEqual(response.status_code, 403)
                    self.assertEqual(
                        self._etat_dettes(),
                        avant,
                    )

    def _verifier_creations_autorisees(self):
        for cas in self.cas:
            with self.subTest(relation=cas["relation"]):
                response = self.client.post(
                    reverse(cas["creation"]),
                    self._donnees(cas),
                )

                nouvelle = cas["modele_dette"].objects.get(
                    description="Nouvelle dette",
                )

                self.assertRedirects(
                    response,
                    reverse(
                        cas["detail"],
                        kwargs={"pk": nouvelle.pk},
                    ),
                    fetch_redirect_response=False,
                )

                self.assertEqual(
                    getattr(
                        nouvelle,
                        f"{cas['relation']}_id",
                    ),
                    cas["fiche"].pk,
                )
                self.assertEqual(
                    nouvelle.montant,
                    Decimal("25000"),
                )
                self.assertEqual(
                    cas["modele_dette"].objects.count(),
                    2,
                )

    def _autre_proprietaire(self):
        utilisateur = get_user_model().objects.create_user(
            username="autre_proprietaire_dettes_abonnement",
            password=None,
        )

        return Proprietaire.objects.create(
            utilisateur=utilisateur,
            nom="Autre propriétaire",
        )

    def test_sans_abonnement_creation_refusee(self):
        self._verifier_creations_refusees()

    def test_abonnement_expire_creation_refusee(self):
        self._periode("expire")
        self._verifier_creations_refusees()

    def test_abonnement_futur_creation_refusee(self):
        self._periode("futur")
        self._verifier_creations_refusees()

    def test_abonnement_annule_creation_refusee(self):
        self._periode("annule")
        self._verifier_creations_refusees()

    def test_abonnement_actif_autorise_creation(self):
        self._periode()
        self._verifier_creations_autorisees()

    def test_grace_autorise_creation(self):
        self._periode("grace")
        self._verifier_creations_autorisees()

    def test_expiration_conserve_consultation_et_export_word(self):
        self._periode("expire")
        avant = self._etat_dettes()

        for cas in self.cas:
            with self.subTest(relation=cas["relation"]):
                response = self.client.get(
                    reverse(cas["liste"]),
                )
                self.assertEqual(response.status_code, 200)

                response = self.client.get(
                    reverse(
                        cas["detail"],
                        kwargs={"pk": cas["dette"].pk},
                    ),
                )
                self.assertEqual(response.status_code, 200)

                response = self.client.get(
                    reverse(
                        cas["word"],
                        kwargs={"pk": cas["dette"].pk},
                    ),
                )

                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.streaming)
                self.assertEqual(
                    response["Content-Type"],
                    (
                        "application/vnd.openxmlformats-officedocument."
                        "wordprocessingml.document"
                    ),
                )
                self.assertEqual(
                    response["X-Content-Type-Options"],
                    "nosniff",
                )
                self.assertIn(
                    "attachment;",
                    response["Content-Disposition"],
                )

                try:
                    contenu = b"".join(
                        response.streaming_content,
                    )
                finally:
                    response.close()

                self.assertTrue(contenu)

                with ZipFile(BytesIO(contenu)) as document:
                    self.assertIn(
                        "word/document.xml",
                        document.namelist(),
                    )

        self.assertEqual(self._etat_dettes(), avant)

    def test_dettes_etrangeres_inaccessibles(self):
        self._periode()
        autre = self._autre_proprietaire()

        for cas in self.cas:
            fiche = cas["modele_fiche"].objects.create(
                proprietaire=autre,
                nom="Fiche étrangère",
                telephone="773456789",
                actif=True,
            )

            dette = self._creer_dette(cas, fiche)

            for route in (cas["detail"], cas["word"]):
                with self.subTest(
                    relation=cas["relation"],
                    route=route,
                ):
                    response = self.client.get(
                        reverse(
                            route,
                            kwargs={"pk": dette.pk},
                        ),
                    )

                    self.assertEqual(response.status_code, 404)

    def test_creation_pour_fiche_etrangere_refusee(self):
        self._periode()
        autre = self._autre_proprietaire()
        avant = self._etat_dettes()

        for cas in self.cas:
            with self.subTest(relation=cas["relation"]):
                fiche = cas["modele_fiche"].objects.create(
                    proprietaire=autre,
                    nom="Fiche étrangère",
                    telephone="773456789",
                    actif=True,
                )

                response = self.client.post(
                    reverse(cas["creation"]),
                    self._donnees(cas, fiche),
                )

                self.assertEqual(response.status_code, 200)
                self.assertIn(
                    cas["relation"],
                    response.context["form"].errors,
                )
                self.assertEqual(
                    self._etat_dettes(),
                    avant,
                )

                response = self.client.get(
                    reverse(cas["creation"]),
                    {cas["relation"]: fiche.pk},
                )

                self.assertEqual(response.status_code, 404)

    def test_creation_pour_fiche_inactive_refusee(self):
        self._periode()
        avant = self._etat_dettes()

        for cas in self.cas:
            with self.subTest(relation=cas["relation"]):
                fiche = cas["fiche"]
                fiche.actif = False
                fiche.save(update_fields=["actif"])

                response = self.client.post(
                    reverse(cas["creation"]),
                    self._donnees(cas),
                )

                self.assertEqual(response.status_code, 200)
                self.assertIn(
                    cas["relation"],
                    response.context["form"].errors,
                )
                self.assertEqual(
                    self._etat_dettes(),
                    avant,
                )

                response = self.client.get(
                    reverse(cas["creation"]),
                    {cas["relation"]: fiche.pk},
                )

                self.assertEqual(response.status_code, 404)

    def test_abonnement_ne_remplace_pas_preuve_connexion(self):
        self._periode()

        session = self.client.session
        session.pop(PREUVE_CONNEXION, None)
        session.save()

        self._verifier_creations_refusees()

        for cas in self.cas:
            with self.subTest(relation=cas["relation"]):
                response = self.client.get(
                    reverse(cas["liste"]),
                )
                self.assertEqual(response.status_code, 403)