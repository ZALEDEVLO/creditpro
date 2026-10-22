from django.core.exceptions import ValidationError
from django.db import models
from django.test import SimpleTestCase
from credit.models import CommandeAbonnement, TransactionAbonnement


class SchemaCommandeAbonnementTests(SimpleTestCase):
    def test_anciennes_transactions_sans_commande_acceptees(self):
        champ = TransactionAbonnement._meta.get_field("commande")
        self.assertTrue(champ.null)
        self.assertTrue(champ.blank)
        self.assertIsNone(TransactionAbonnement().commande_id)

    def test_tentatives_sont_plusieurs_pour_une_commande(self):
        champ = TransactionAbonnement._meta.get_field("commande")
        self.assertFalse(champ.unique)
        self.assertEqual(champ.remote_field.related_name, "tentatives")
        self.assertIs(champ.remote_field.on_delete, models.PROTECT)

    def test_periode_de_commande_est_unique(self):
        champ = CommandeAbonnement._meta.get_field("abonnement")
        self.assertTrue(champ.unique)
        self.assertTrue(champ.null)
        self.assertFalse(champ.editable)
        self.assertIsNone(CommandeAbonnement().abonnement_id)

    def test_champs_de_commande_non_editables_sur_transaction(self):
        self.assertFalse(TransactionAbonnement._meta.get_field("commande").editable)

    def test_contraintes_de_commande_presentes(self):
        noms = {c.name for c in CommandeAbonnement._meta.constraints}
        self.assertEqual(noms, {
            "credit_cmd_montant_positif", "credit_cmd_devise_valide",
            "credit_cmd_env_valide", "credit_cmd_type_valide",
        })
