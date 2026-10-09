from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse

from credit.admin import ProprietaireAdminForm
from credit.models import Proprietaire


class AdministrationProprietairesTests(TestCase):
    """Vérifie la gestion administrative des profils propriétaires."""

    @classmethod
    def setUpTestData(cls):
        User = get_user_model()

        cls.administrateur = User.objects.create_superuser(
            username="admin_test",
            email="admin@example.com",
            password="Admin-Test-2026!",
        )

        cls.utilisateur_proprietaire = User.objects.create_user(
            username="proprietaire_test",
            password="Proprietaire-Test-2026!",
        )

        cls.proprietaire = Proprietaire.objects.create(
            utilisateur=cls.utilisateur_proprietaire,
            nom="Propriétaire existant",
            telephone="771234567",
            nom_activite="Activité existante",
        )

        cls.compte_disponible = User.objects.create_user(
            username="nouveau_proprietaire",
            password="Nouveau-Test-2026!",
        )

        cls.employe_admin = User.objects.create_user(
            username="employe_admin",
            password="Employe-Test-2026!",
            is_staff=True,
        )

        # Même avec les permissions du modèle, un membre du personnel
        # non superutilisateur doit être refusé par notre configuration.
        permissions = Permission.objects.filter(
            content_type__app_label="credit",
            content_type__model="proprietaire",
        )
        cls.employe_admin.user_permissions.set(permissions)

    def url_liste(self):
        return reverse("admin:credit_proprietaire_changelist")

    def url_ajout(self):
        return reverse("admin:credit_proprietaire_add")

    def url_modification(self):
        return reverse(
            "admin:credit_proprietaire_change",
            args=[self.proprietaire.pk],
        )

    def url_suppression(self):
        return reverse(
            "admin:credit_proprietaire_delete",
            args=[self.proprietaire.pk],
        )

    def donnees_profil(self, **modifications):
        donnees = {
            "utilisateur": str(self.compte_disponible.pk),
            "nom": "Nouveau propriétaire",
            "telephone": "770000001",
            "nom_activite": "Nouvelle activité",
            "adresse": "Dakar",
            "actif": "on",
            "_save": "Enregistrer",
        }
        donnees.update(modifications)
        return donnees

    # --------------------------------------------------
    # Accès aux pages
    # --------------------------------------------------
    def test_anonyme_redirige_vers_connexion_admin(self):
        reponse = self.client.get(self.url_liste())

        self.assertEqual(reponse.status_code, 302)
        self.assertTrue(
            reponse.url.startswith(reverse("admin:login"))
        )

    def test_proprietaire_sans_statut_equipe_refuse(self):
        self.client.force_login(self.utilisateur_proprietaire)

        for url in (
            self.url_liste(),
            self.url_ajout(),
            self.url_modification(),
        ):
            with self.subTest(url=url):
                reponse = self.client.get(url)

                self.assertEqual(reponse.status_code, 302)
                self.assertTrue(
                    reponse.url.startswith(reverse("admin:login"))
                )

    def test_employe_non_superutilisateur_refuse(self):
        self.client.force_login(self.employe_admin)

        for url in (
            self.url_liste(),
            self.url_ajout(),
            self.url_modification(),
        ):
            with self.subTest(url=url):
                reponse = self.client.get(url)
                self.assertEqual(reponse.status_code, 403)

        reponse = self.client.post(
            self.url_ajout(),
            data=self.donnees_profil(),
        )

        self.assertEqual(reponse.status_code, 403)
        self.assertEqual(Proprietaire.objects.count(), 1)

    def test_superutilisateur_accede_aux_pages(self):
        self.client.force_login(self.administrateur)

        for url in (
            self.url_liste(),
            self.url_ajout(),
            self.url_modification(),
        ):
            with self.subTest(url=url):
                reponse = self.client.get(url)
                self.assertEqual(reponse.status_code, 200)

    # --------------------------------------------------
    # Création et choix des comptes
    # --------------------------------------------------
    def test_creation_profil_par_administrateur(self):
        self.client.force_login(self.administrateur)

        reponse = self.client.post(
            self.url_ajout(),
            data=self.donnees_profil(),
        )

        self.assertRedirects(reponse, self.url_liste())

        profil = Proprietaire.objects.get(
            utilisateur=self.compte_disponible,
        )

        self.assertEqual(profil.nom, "Nouveau propriétaire")
        self.assertEqual(profil.telephone, "770000001")
        self.assertEqual(profil.nom_activite, "Nouvelle activité")
        self.assertEqual(profil.adresse, "Dakar")
        self.assertTrue(profil.actif)
        self.assertEqual(Proprietaire.objects.count(), 2)

    def test_selection_limitee_aux_comptes_disponibles(self):
        self.client.force_login(self.administrateur)
        reponse = self.client.get(self.url_ajout())

        self.assertEqual(reponse.status_code, 200)

        champ = reponse.context["adminform"].form.fields["utilisateur"]
        comptes = set(
            champ.queryset.values_list("pk", flat=True)
        )

        self.assertIn(self.compte_disponible.pk, comptes)
        self.assertNotIn(self.utilisateur_proprietaire.pk, comptes)
        self.assertNotIn(self.employe_admin.pk, comptes)
        self.assertNotIn(self.administrateur.pk, comptes)

    def test_formulaire_refuse_compte_administratif(self):
        for utilisateur in (
            self.employe_admin,
            self.administrateur,
        ):
            with self.subTest(utilisateur=utilisateur.username):
                form = ProprietaireAdminForm(
                    data=self.donnees_profil(
                        utilisateur=str(utilisateur.pk),
                    ),
                )

                self.assertFalse(form.is_valid())
                self.assertIn("utilisateur", form.errors)

        self.assertEqual(Proprietaire.objects.count(), 1)

    def test_formulaire_refuse_compte_deja_rattache(self):
        form = ProprietaireAdminForm(
            data=self.donnees_profil(
                utilisateur=str(self.utilisateur_proprietaire.pk),
            ),
        )

        self.assertFalse(form.is_valid())
        self.assertIn("utilisateur", form.errors)
        self.assertEqual(Proprietaire.objects.count(), 1)

    # --------------------------------------------------
    # Modification et suspension
    # --------------------------------------------------
    def test_suspension_espace_sans_suppression_du_compte(self):
        self.client.force_login(self.administrateur)
        donnees = self.donnees_profil(
            nom=self.proprietaire.nom,
        )
        donnees.pop("actif")

        reponse = self.client.post(
            self.url_modification(),
            data=donnees,
        )

        self.assertRedirects(reponse, self.url_liste())

        self.proprietaire.refresh_from_db()
        self.utilisateur_proprietaire.refresh_from_db()

        self.assertFalse(self.proprietaire.actif)
        self.assertTrue(self.utilisateur_proprietaire.is_active)
        self.assertEqual(
            self.proprietaire.utilisateur_id,
            self.utilisateur_proprietaire.pk,
        )
        self.assertEqual(Proprietaire.objects.count(), 1)

    def test_compte_associe_non_modifiable(self):
        self.client.force_login(self.administrateur)

        reponse = self.client.get(self.url_modification())
        self.assertEqual(reponse.status_code, 200)

        form = reponse.context["adminform"].form
        self.assertNotIn("utilisateur", form.fields)

        # Envoi volontaire d'un autre compte malgré le champ en lecture seule.
        reponse = self.client.post(
            self.url_modification(),
            data=self.donnees_profil(
                utilisateur=str(self.compte_disponible.pk),
                nom="Nom modifié",
            ),
        )

        self.assertRedirects(reponse, self.url_liste())
        self.proprietaire.refresh_from_db()

        self.assertEqual(self.proprietaire.nom, "Nom modifié")
        self.assertEqual(
            self.proprietaire.utilisateur_id,
            self.utilisateur_proprietaire.pk,
        )

    # --------------------------------------------------
    # Suppression
    # --------------------------------------------------
    def test_suppression_profil_interdite(self):
        self.client.force_login(self.administrateur)

        reponse = self.client.get(self.url_suppression())
        self.assertEqual(reponse.status_code, 403)

        reponse = self.client.post(
            self.url_suppression(),
            data={"post": "yes"},
        )
        self.assertEqual(reponse.status_code, 403)

        self.assertTrue(
            Proprietaire.objects.filter(
                pk=self.proprietaire.pk,
            ).exists()
        )

    def test_aucune_action_de_suppression_en_masse(self):
        self.client.force_login(self.administrateur)
        reponse = self.client.get(self.url_liste())

        self.assertEqual(reponse.status_code, 200)
        self.assertIsNone(reponse.context["action_form"])