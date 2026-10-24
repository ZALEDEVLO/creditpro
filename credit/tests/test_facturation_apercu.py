"""Apercu PDF technique : aucun document fiscal ni message envoye."""
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.test import SimpleTestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from credit.models import Abonnement, CommandeAbonnement, DossierFacturationAbonnement, OffreAbonnement, ParametresAbonnement, Proprietaire, TransactionAbonnement
from credit.facturation_preparation_services import preparer_dossier_facturation
from credit.transaction_abonnement_services import preparer_transaction_abonnement
from credit import facturation_apercu_services as services
from credit import facturation_apercu_views as vues


class RenduApercuPDFTests(SimpleTestCase):
    def donnees(self):
        return SimpleNamespace(pk=uuid4(), nom_destinataire="Destinataire École", email_destinataire="apercu@example.com", nom_offre="Mensuelle", montant_commande=Decimal("3000"), debut_periode=timezone.now(), fin_periode=timezone.now()+timedelta(days=30))

    def test_rendu_pdf_valide_avec_accents(self):
        resultat = services._rendre_pdf(self.donnees())
        self.assertTrue(resultat.startswith(b"%PDF-"))
        self.assertGreater(len(resultat), 1000)

    def test_rendu_repetable_meme_instantane(self):
        donnees = self.donnees()
        self.assertEqual(services._rendre_pdf(donnees), services._rendre_pdf(donnees))

    def test_balises_sont_echappees(self):
        _, police = services._bibliotheque()
        self.assertIn("&lt;img", services._texte('<img src="https://example.com/">', police))

    def test_controle_invisible_refuse(self):
        _, police = services._bibliotheque()
        with self.assertRaises(ValidationError):
            services._texte("Nom\x00cache", police)

    def test_glyphe_absent_refuse_sans_remplacement_silencieux(self):
        _, police = services._bibliotheque()
        with self.assertRaises(ValidationError):
            services._texte("Nom 🧪", police)


@override_settings(FACTURATION_PREPARATION_ENABLED=True, FACTURATION_APERCU_ENABLED=True, PAYTECH_ENV="prod", PAYTECH_ENABLED=False, EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class AccesApercuPDFTests(TransactionTestCase):
    def setUp(self):
        self.utilisateur = get_user_model().objects.create_user(username="apercu-pdf-test", password=None)
        self.proprietaire, _ = Proprietaire.objects.get_or_create(utilisateur=self.utilisateur, defaults={"nom": "Aperçu fictif"})
        self.proprietaire.email = "apercu@example.com"
        self.proprietaire.email_verifie_le = timezone.now()
        self.proprietaire.save()
        ParametresAbonnement.objects.get_or_create(pk=1)
        offre = OffreAbonnement.objects.create(code="apercu-pdf-test", nom="Mensuelle", type_offre="mensuelle", prix=Decimal("3000"))
        self.paiement, _ = preparer_transaction_abonnement(proprietaire_id=self.proprietaire.pk, offre_code=offre.code, prestataire="paytech", environnement="production")
        maintenant = timezone.now()
        periode = Abonnement.objects.create(proprietaire=self.proprietaire, offre=offre, nom_offre_applique=offre.nom, type_offre_applique="mensuelle", prix_applique=offre.prix, debut_le=maintenant, echeance_le=maintenant+timedelta(days=30), fin_grace_le=maintenant+timedelta(days=33))
        self.paiement.statut = "payee"
        self.paiement.paiement_confirme_le = maintenant
        self.paiement.reference_prestataire = "token_prive_ne_pas_imprimer"
        self.paiement.statut_prestataire = "completed"
        self.paiement.dernier_code_prestataire = "1"
        self.paiement.montant_verifie = offre.prix
        self.paiement.derniere_verification_reussie_le = maintenant
        self.paiement.abonnement = periode
        self.paiement.attribution_effectuee_le = maintenant
        self.paiement.email_facturation = self.proprietaire.email
        self.paiement.save()
        CommandeAbonnement.objects.filter(pk=self.paiement.commande_id).update(abonnement=periode)
        self.dossier, _ = preparer_dossier_facturation(proprietaire_id=self.proprietaire.pk, transaction_id=self.paiement.pk)
        self.client.force_login(self.utilisateur)
        p = patch.object(vues, "_proprietaire_de_la_requete", return_value=self.proprietaire)
        self.identite = p.start()
        self.addCleanup(p.stop)
        p = patch("httpx.Client", side_effect=AssertionError("Reseau interdit"))
        p.start()
        self.addCleanup(p.stop)

    def url(self):
        return reverse("proprietaire_abonnement:dossier_facturation_apercu", kwargs={"pk":self.dossier.pk})

    def generer(self):
        return services.generer_apercu_dossier_pdf(proprietaire_id=self.proprietaire.pk, dossier_id=self.dossier.pk)

    def test_service_produit_pdf(self):
        self.assertTrue(self.generer().startswith(b"%PDF-"))

    def test_lecture_sans_modifier_dossier(self):
        avant = (self.dossier.cree_le, self.dossier.etat, self.dossier.emetteur)
        with patch("django.core.mail.send_mail", side_effect=AssertionError("Envoi interdit")):
            self.generer()
        self.dossier.refresh_from_db()
        self.assertEqual(avant, (self.dossier.cree_le, self.dossier.etat, self.dossier.emetteur))
        self.assertEqual(DossierFacturationAbonnement.objects.count(), 1)

    def test_autre_proprietaire_refuse_service(self):
        with self.assertRaises(DossierFacturationAbonnement.DoesNotExist):
            services.generer_apercu_dossier_pdf(proprietaire_id=self.proprietaire.pk+10000, dossier_id=self.dossier.pk)

    @override_settings(FACTURATION_APERCU_ENABLED=False)
    def test_service_desactive(self):
        with self.assertRaises(ImproperlyConfigured):
            self.generer()

    def test_anomalie_bloque_apercu(self):
        TransactionAbonnement.objects.filter(pk=self.paiement.pk).update(a_verifier=True, motif_verification="Examen manuel")
        with self.assertRaises(ValidationError):
            self.generer()

    def test_paiement_test_refuse(self):
        TransactionAbonnement.objects.filter(pk=self.paiement.pk).update(environnement="test")
        with self.assertRaises(ValidationError):
            self.generer()

    def test_visiteur_anonyme_redirige(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url()).status_code, 302)

    def test_telechargement_prive(self):
        reponse = self.client.get(self.url())
        self.assertEqual(reponse.status_code, 200)
        self.assertEqual(reponse["Content-Type"], "application/pdf")
        self.assertIn("attachment", reponse["Content-Disposition"])
        self.assertIn("no-store", reponse["Cache-Control"])
        self.assertEqual(reponse["Referrer-Policy"], "no-referrer")

    def test_autre_proprietaire_recoit_404(self):
        utilisateur = get_user_model().objects.create_user(username="autre-apercu", password=None)
        autre, _ = Proprietaire.objects.get_or_create(utilisateur=utilisateur, defaults={"nom":"Autre"})
        self.identite.return_value = autre
        self.assertEqual(self.client.get(self.url()).status_code, 404)

    @override_settings(FACTURATION_APERCU_ENABLED=False)
    def test_route_desactivee(self):
        self.assertEqual(self.client.get(self.url()).status_code, 503)

    def test_post_refuse(self):
        self.assertEqual(self.client.post(self.url()).status_code, 405)

    def test_token_absent_pdf(self):
        self.assertNotIn(self.paiement.reference_prestataire.encode(), self.generer())

    def test_emetteur_renseigne_ne_transforme_pas_apercu_en_facture(self):
        DossierFacturationAbonnement.objects.filter(pk=self.dossier.pk).update(emetteur={"nom":"Fictif"})
        self.assertEqual(self.client.get(self.url()).status_code, 409)
