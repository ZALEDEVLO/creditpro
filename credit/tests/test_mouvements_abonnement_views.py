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
    ModePaiement,
    Paiement,
    Proprietaire,
    ReglementFournisseur,
    StatutPaiement,
)
from credit.tests.abonnement_fixtures import (
    preparer_abonnements_mouvements,
)
from credit.views import PREUVE_CONNEXION


@override_settings(USE_TZ=True, TIME_ZONE="Africa/Dakar")
class MouvementsAbonnementViewsTests(TestCase):
    """Teste l'abonnement, l'isolation et les actions des vues financières."""

    def setUp(self):
        self.maintenant = timezone.now()
        self.date_test = timezone.localdate()

        self.utilisateur = get_user_model().objects.create_user(
            username="mouvements_abonnement_views",
            password=None,
        )

        self.proprietaire = Proprietaire.objects.create(
            utilisateur=self.utilisateur,
            nom="Propriétaire principal",
            email="mouvements-vues@example.com",
            email_verifie_le=self.maintenant - timedelta(days=1),
            actif=True,
        )

        self.cas = [
            {
                "nom": "encaissement",
                "relation": "client",
                "modele_fiche": Client,
                "modele_dette": Dette,
                "modele": Paiement,
                "creation": "credit:paiement_creer",
                "liste": "credit:paiement_liste",
                "detail": "credit:paiement_detail",
                "annulation": "credit:paiement_annuler",
            },
            {
                "nom": "reglement",
                "relation": "fournisseur",
                "modele_fiche": Fournisseur,
                "modele_dette": DetteFournisseur,
                "modele": ReglementFournisseur,
                "creation": "credit:reglement_fournisseur_creer",
                "liste": "credit:reglement_fournisseur_liste",
                "detail": "credit:reglement_fournisseur_detail",
                "annulation": "credit:reglement_fournisseur_annuler",
                "word": "credit:reglement_fournisseur_word",
            },
        ]

        for cas in self.cas:
            fiche = cas["modele_fiche"].objects.create(
                proprietaire=self.proprietaire,
                nom=f"Fiche {cas['nom']}",
                telephone="771234567",
                actif=True,
            )

            dette = cas["modele_dette"].objects.create(
                **{
                    cas["relation"]: fiche,
                    "date": self.date_test,
                    "montant": Decimal("100000"),
                }
            )

            mouvement = cas["modele"].objects.create(
                dette=dette,
                montant=Decimal("10000"),
                date_paiement=self.date_test,
                mode_paiement=ModePaiement.ESPECES,
                statut=StatutPaiement.VALIDE,
                reference=f"REF-INITIAL-{cas['nom']}",
                note_interne="Mouvement initial",
            )

            cas["fiche"] = fiche
            cas["dette"] = dette
            cas["mouvement"] = mouvement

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

    def _periode(self, etat="actif"):
        preparer_abonnements_mouvements(self.proprietaire)

        valeurs = {}

        if etat == "expire":
            valeurs = {
                "debut_le": self.maintenant - timedelta(days=40),
                "echeance_le": self.maintenant - timedelta(days=10),
                "fin_grace_le": self.maintenant - timedelta(days=7),
            }

        elif etat == "futur":
            valeurs = {
                "debut_le": self.maintenant + timedelta(days=1),
                "echeance_le": self.maintenant + timedelta(days=31),
                "fin_grace_le": self.maintenant + timedelta(days=34),
            }

        elif etat == "grace":
            valeurs = {
                "debut_le": self.maintenant - timedelta(days=31),
                "echeance_le": self.maintenant - timedelta(days=1),
                "fin_grace_le": self.maintenant + timedelta(days=2),
            }

        elif etat == "annule":
            valeurs = {
                "annule_le": (
                    self.maintenant - timedelta(minutes=1)
                ),
                "motif_annulation": "Annulation de test",
            }

        elif etat != "actif":
            raise ValueError(f"État de test inconnu : {etat}")

        if valeurs:
            nombre = Abonnement.objects.filter(
                proprietaire=self.proprietaire,
            ).update(**valeurs)

            self.assertEqual(nombre, 1)

    def _donnees_creation(self, cas, dette=None):
        if dette is None:
            dette = cas["dette"]

        return {
            "dette": str(dette.pk),
            "montant": "25000",
            "date_paiement": self.date_test.isoformat(),
            "mode_paiement": ModePaiement.ESPECES,
            "reference": "REF-NOUVEAU",
            "note_interne": "Création depuis la vue",
        }

    def _etat_base(self):
        modeles = (
            Paiement,
            ReglementFournisseur,
            Dette,
            DetteFournisseur,
            Abonnement,
        )

        return [
            list(modele.objects.order_by("pk").values())
            for modele in modeles
        ]

    def _totaux(self):
        valeurs = []

        for cas in self.cas:
            cas["dette"].refresh_from_db()
            valeurs.append(
                (
                    cas["dette"].solde,
                    cas["dette"].total_paye,
                )
            )

        valeurs.extend(
            [
                self.cas[0]["fiche"].total_recu,
                self.cas[1]["fiche"].total_verse,
            ]
        )

        return valeurs

    def _verifier_ecritures_refusees(self):
        avant = self._etat_base()
        totaux_avant = self._totaux()

        for cas in self.cas:
            operations = (
                (
                    "creation",
                    reverse(cas["creation"]),
                    self._donnees_creation(cas),
                ),
                (
                    "annulation",
                    reverse(
                        cas["annulation"],
                        kwargs={"pk": cas["mouvement"].pk},
                    ),
                    {"motif_annulation": "Erreur de saisie"},
                ),
            )

            for operation, url, donnees in operations:
                for methode in ("get", "post"):
                    with self.subTest(
                        circuit=cas["nom"],
                        operation=operation,
                        methode=methode,
                    ):
                        if methode == "get":
                            response = self.client.get(url)
                        else:
                            response = self.client.post(url, donnees)

                        self.assertEqual(response.status_code, 403)
                        self.assertEqual(self._etat_base(), avant)
                        self.assertEqual(self._totaux(), totaux_avant)

    def _verifier_operations_autorisees(self):
        for cas in self.cas:
            with self.subTest(circuit=cas["nom"]):
                modele = cas["modele"]
                dette = cas["dette"]

                compte_avant = modele.objects.count()
                solde_avant = dette.solde

                response = self.client.get(
                    reverse(cas["creation"]),
                )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    modele.objects.count(),
                    compte_avant,
                )

                response = self.client.post(
                    reverse(cas["creation"]),
                    self._donnees_creation(cas),
                )

                self.assertEqual(response.status_code, 302)

                nouveau = modele.objects.get(
                    reference="REF-NOUVEAU",
                )

                self.assertRedirects(
                    response,
                    reverse(
                        cas["detail"],
                        kwargs={"pk": nouveau.pk},
                    ),
                    fetch_redirect_response=False,
                )

                dette.refresh_from_db()

                self.assertEqual(nouveau.dette_id, dette.pk)
                self.assertEqual(
                    nouveau.montant,
                    Decimal("25000"),
                )
                self.assertEqual(
                    nouveau.statut,
                    StatutPaiement.VALIDE,
                )
                self.assertEqual(
                    dette.solde,
                    solde_avant - Decimal("25000"),
                )

                url_annulation = reverse(
                    cas["annulation"],
                    kwargs={"pk": nouveau.pk},
                )

                avant_confirmation = self._etat_base()

                response = self.client.get(url_annulation)

                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    self._etat_base(),
                    avant_confirmation,
                )

                response = self.client.post(
                    url_annulation,
                    {"motif_annulation": "Erreur de saisie"},
                )

                self.assertRedirects(
                    response,
                    reverse(
                        cas["detail"],
                        kwargs={"pk": nouveau.pk},
                    ),
                    fetch_redirect_response=False,
                )

                nouveau.refresh_from_db()
                dette.refresh_from_db()

                self.assertEqual(
                    nouveau.statut,
                    StatutPaiement.ANNULE,
                )
                self.assertEqual(
                    nouveau.motif_annulation,
                    "Erreur de saisie",
                )
                self.assertIsNotNone(nouveau.annule_le)
                self.assertEqual(dette.solde, solde_avant)
                self.assertEqual(
                    modele.objects.count(),
                    compte_avant + 1,
                )

    # --------------------------------------------------
    # Refus des écritures
    # --------------------------------------------------
    def test_sans_abonnement_ecritures_refusees(self):
        self._verifier_ecritures_refusees()

    def test_abonnement_expire_ecritures_refusees(self):
        self._periode("expire")
        self._verifier_ecritures_refusees()

    def test_abonnement_futur_ecritures_refusees(self):
        self._periode("futur")
        self._verifier_ecritures_refusees()

    def test_abonnement_annule_ecritures_refusees(self):
        self._periode("annule")
        self._verifier_ecritures_refusees()

    # --------------------------------------------------
    # Autorisations
    # --------------------------------------------------
    def test_abonnement_actif_autorise_operations(self):
        self._periode()
        self._verifier_operations_autorisees()

    def test_grace_autorise_operations(self):
        self._periode("grace")
        self._verifier_operations_autorisees()

    # --------------------------------------------------
    # Consultation après expiration
    # --------------------------------------------------
    def test_expiration_conserve_consultation_et_word(self):
        self._periode("expire")
        avant = self._etat_base()
        totaux_avant = self._totaux()

        for cas in self.cas:
            with self.subTest(circuit=cas["nom"]):
                response = self.client.get(
                    reverse(cas["liste"]),
                )
                self.assertEqual(response.status_code, 200)

                identifiants = [
                    mouvement.pk
                    for mouvement in response.context[
                        "page_obj"
                    ].object_list
                ]
                self.assertIn(
                    cas["mouvement"].pk,
                    identifiants,
                )

                response = self.client.get(
                    reverse(
                        cas["detail"],
                        kwargs={"pk": cas["mouvement"].pk},
                    ),
                )
                self.assertEqual(response.status_code, 200)

                if "word" in cas:
                    response = self.client.get(
                        reverse(
                            cas["word"],
                            kwargs={"pk": cas["mouvement"].pk},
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

        self.assertEqual(self._etat_base(), avant)
        self.assertEqual(self._totaux(), totaux_avant)

    def test_deja_annule_redirige_apres_expiration(self):
        self._periode("expire")

        for cas in self.cas:
            mouvement = cas["mouvement"]
            mouvement.statut = StatutPaiement.ANNULE
            mouvement.motif_annulation = "Annulation initiale"
            mouvement.annule_le = (
                self.maintenant - timedelta(days=1)
            )
            mouvement.full_clean()
            mouvement.save()

        avant = self._etat_base()
        totaux_avant = self._totaux()

        for cas in self.cas:
            url = reverse(
                cas["annulation"],
                kwargs={"pk": cas["mouvement"].pk},
            )

            for methode in ("get", "post"):
                with self.subTest(
                    circuit=cas["nom"],
                    methode=methode,
                ):
                    if methode == "get":
                        response = self.client.get(url)
                    else:
                        response = self.client.post(
                            url,
                            {"motif_annulation": "Nouveau motif"},
                        )

                    self.assertRedirects(
                        response,
                        reverse(
                            cas["detail"],
                            kwargs={"pk": cas["mouvement"].pk},
                        ),
                        fetch_redirect_response=False,
                    )
                    self.assertEqual(self._etat_base(), avant)
                    self.assertEqual(self._totaux(), totaux_avant)

    # --------------------------------------------------
    # Isolation et preuve de connexion
    # --------------------------------------------------
    def test_donnees_etrangeres_inaccessibles(self):
        self._periode()

        autre_utilisateur = get_user_model().objects.create_user(
            username="autre_mouvements_abonnement_views",
            password=None,
        )

        autre = Proprietaire.objects.create(
            utilisateur=autre_utilisateur,
            nom="Autre propriétaire",
        )

        for cas in self.cas:
            with self.subTest(circuit=cas["nom"]):
                fiche = cas["modele_fiche"].objects.create(
                    proprietaire=autre,
                    nom="Fiche étrangère",
                    telephone="773456789",
                    actif=True,
                )

                dette = cas["modele_dette"].objects.create(
                    **{
                        cas["relation"]: fiche,
                        "date": self.date_test,
                        "montant": Decimal("100000"),
                    }
                )

                mouvement = cas["modele"].objects.create(
                    dette=dette,
                    montant=Decimal("10000"),
                    date_paiement=self.date_test,
                    mode_paiement=ModePaiement.ESPECES,
                    statut=StatutPaiement.VALIDE,
                    reference="REF-ETRANGER",
                )

                avant = self._etat_base()
                solde_avant = dette.solde

                routes = [cas["detail"]]
                if "word" in cas:
                    routes.append(cas["word"])

                for route in routes:
                    response = self.client.get(
                        reverse(
                            route,
                            kwargs={"pk": mouvement.pk},
                        ),
                    )
                    self.assertEqual(response.status_code, 404)

                url_annulation = reverse(
                    cas["annulation"],
                    kwargs={"pk": mouvement.pk},
                )

                response = self.client.get(url_annulation)
                self.assertEqual(response.status_code, 404)

                response = self.client.post(
                    url_annulation,
                    {"motif_annulation": "Erreur de saisie"},
                )
                self.assertEqual(response.status_code, 404)

                response = self.client.get(
                    reverse(cas["creation"]),
                    {"dette": dette.pk},
                )
                self.assertEqual(response.status_code, 404)

                response = self.client.post(
                    reverse(cas["creation"]),
                    self._donnees_creation(cas, dette),
                )
                self.assertEqual(response.status_code, 200)
                self.assertIn(
                    "dette",
                    response.context["form"].errors,
                )

                response = self.client.get(
                    reverse(cas["liste"]),
                )
                self.assertEqual(response.status_code, 200)
                self.assertNotIn(
                    mouvement.pk,
                    [
                        element.pk
                        for element in response.context[
                            "page_obj"
                        ].object_list
                    ],
                )

                dette.refresh_from_db()

                self.assertEqual(dette.solde, solde_avant)
                self.assertEqual(self._etat_base(), avant)

    def test_abonnement_ne_remplace_pas_preuve_connexion(self):
        self._periode()

        session = self.client.session
        session.pop(PREUVE_CONNEXION, None)
        session.save()

        self._verifier_ecritures_refusees()

        avant = self._etat_base()

        for cas in self.cas:
            routes = [
                (cas["liste"], None),
                (cas["detail"], cas["mouvement"].pk),
            ]

            if "word" in cas:
                routes.append(
                    (cas["word"], cas["mouvement"].pk),
                )

            for route, pk in routes:
                with self.subTest(
                    circuit=cas["nom"],
                    route=route,
                ):
                    kwargs = {"pk": pk} if pk is not None else None

                    response = self.client.get(
                        reverse(route, kwargs=kwargs),
                    )

                    self.assertEqual(response.status_code, 403)
                    self.assertEqual(self._etat_base(), avant)

    # --------------------------------------------------
    # Affichage des actions selon l'abonnement
    # --------------------------------------------------
    def _verifier_affichage_actions(self, *, autorise):
        message = (
            "Aucun abonnement en cours ou en période de grâce"
        )

        avant = self._etat_base()
        totaux_avant = self._totaux()

        for cas in self.cas:
            with self.subTest(circuit=cas["nom"]):
                mouvement = cas["mouvement"]
                dette = cas["dette"]

                url_creation = reverse(cas["creation"])
                url_detail = reverse(
                    cas["detail"],
                    kwargs={"pk": mouvement.pk},
                )
                url_annulation = reverse(
                    cas["annulation"],
                    kwargs={"pk": mouvement.pk},
                )

                # Liste : contexte, message et bouton de création.
                response = self.client.get(
                    reverse(cas["liste"]),
                )

                self.assertEqual(response.status_code, 200)
                self.assertIs(
                    response.context["ecritures_autorisees"],
                    autorise,
                )
                self.assertContains(
                    response,
                    f'href="{url_detail}"',
                )

                if autorise:
                    self.assertContains(
                        response,
                        f'href="{url_creation}"',
                    )
                    self.assertNotContains(response, message)
                else:
                    self.assertNotContains(
                        response,
                        f'href="{url_creation}"',
                    )
                    self.assertContains(response, message)

                # La liste fournisseurs propose aussi l'annulation
                # dans les options de son menu d'actions.
                if cas["nom"] == "reglement":
                    option_annulation = (
                        f'value="{url_annulation}"'
                    )

                    if autorise:
                        self.assertContains(
                            response,
                            option_annulation,
                        )
                    else:
                        self.assertNotContains(
                            response,
                            option_annulation,
                        )

                # Détail : consultation et téléchargement conservés.
                response = self.client.get(url_detail)

                self.assertEqual(response.status_code, 200)
                self.assertIs(
                    response.context["ecritures_autorisees"],
                    autorise,
                )

                url_liste = reverse(cas["liste"])
                self.assertContains(
                    response,
                    f'href="{url_liste}"',
                )

                if cas["nom"] == "encaissement":
                    route_dette = "credit:dette_detail"
                    route_fiche = "credit:client_detail"
                    route_word = "credit:recu_telecharger_word"
                else:
                    route_dette = "credit:dette_fournisseur_detail"
                    route_fiche = "credit:fournisseur_detail"
                    route_word = cas["word"]

                url_dette = reverse(
                    route_dette,
                    kwargs={"pk": dette.pk},
                )
                url_fiche = reverse(
                    route_fiche,
                    kwargs={"pk": cas["fiche"].pk},
                )
                url_word = reverse(
                    route_word,
                    kwargs={"pk": mouvement.pk},
                )

                self.assertContains(
                    response,
                    f'href="{url_dette}"',
                )
                self.assertContains(
                    response,
                    f'href="{url_fiche}"',
                )
                self.assertContains(
                    response,
                    f'href="{url_word}"',
                )

                lien_nouveau_mouvement = (
                    f'href="{url_creation}?dette={dette.pk}"'
                )

                if autorise:
                    self.assertContains(
                        response,
                        f'href="{url_annulation}"',
                    )
                    self.assertContains(
                        response,
                        lien_nouveau_mouvement,
                    )
                    self.assertNotContains(response, message)
                else:
                    self.assertNotContains(
                        response,
                        f'href="{url_annulation}"',
                    )
                    self.assertNotContains(
                        response,
                        lien_nouveau_mouvement,
                    )
                    self.assertContains(response, message)

        self.assertEqual(self._etat_base(), avant)
        self.assertEqual(self._totaux(), totaux_avant)

    def test_sans_abonnement_masque_actions_ecriture(self):
        self._verifier_affichage_actions(autorise=False)

    def test_expiration_masque_actions_ecriture(self):
        self._periode("expire")
        self._verifier_affichage_actions(autorise=False)

    def test_periode_future_masque_actions_ecriture(self):
        self._periode("futur")
        self._verifier_affichage_actions(autorise=False)

    def test_periode_annulee_masque_actions_ecriture(self):
        self._periode("annule")
        self._verifier_affichage_actions(autorise=False)

    def test_abonnement_actif_affiche_actions_ecriture(self):
        self._periode()
        self._verifier_affichage_actions(autorise=True)

    def test_grace_affiche_actions_ecriture(self):
        self._periode("grace")
        self._verifier_affichage_actions(autorise=True)