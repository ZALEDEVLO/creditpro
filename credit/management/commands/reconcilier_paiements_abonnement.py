"""Rattrapage : verifie des factures connues, ne cree jamais de facture."""
from django.core.management.base import BaseCommand, CommandError
from django.core.exceptions import ValidationError, ImproperlyConfigured
from django.db import DatabaseError
from credit.models import TransactionAbonnement
from credit.paydunya_configuration import exiger_paiement_active, environnement_configure, attribution_active
from credit.paydunya_services import ErreurPayDunya
from credit.paydunya_verification_services import verifier_paiement_abonnement
from credit.abonnement_attribution_services import attribuer_periode_transaction


class Command(BaseCommand):
    help = "Verifie puis attribue les paiements connus sans periode. Aucun nouveau paiement."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=50)
        parser.add_argument("--transaction", default=None)
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        try:
            exiger_paiement_active()
        except ImproperlyConfigured as exc:
            raise CommandError(str(exc)) from None
        if not 1 <= options["limit"] <= 500:
            raise CommandError("--limit doit etre compris entre 1 et 500.")
        if not attribution_active():
            raise CommandError("L'attribution de cet environnement est desactivee.")
        qs = TransactionAbonnement.objects.filter(
            environnement=environnement_configure(), abonnement__isnull=True,
            reference_prestataire__isnull=False,
            statut__in=["en_attente", "payee", "creation_en_cours"],
        ).order_by("derniere_verification_le", "cree_le")
        if options["transaction"]:
            import uuid
            try:
                identifiant = uuid.UUID(options["transaction"])
            except ValueError:
                raise CommandError("Identifiant de transaction invalide.") from None
            qs = qs.filter(pk=identifiant)
        candidats = list(qs[:options["limit"]])
        echecs = 0
        for paiement in candidats:
            if options["dry_run"]:
                self.stdout.write(f"A examiner : {paiement.pk}")
                continue
            try:
                paiement, _ = verifier_paiement_abonnement(
                    proprietaire_id=paiement.proprietaire_id, transaction_id=paiement.pk,
                )
                if paiement.statut == "payee":
                    _, cree = attribuer_periode_transaction(
                        proprietaire_id=paiement.proprietaire_id, transaction_id=paiement.pk,
                    )
                    self.stdout.write(f"{paiement.pk} : periode {'attribuee' if cree else 'deja attribuee'}")
                else:
                    self.stdout.write(f"{paiement.pk} : {paiement.statut}")
            except (ValidationError, ImproperlyConfigured, ErreurPayDunya, DatabaseError):
                echecs += 1
                self.stderr.write(f"{paiement.pk} : verification ou attribution non aboutie ; examen requis.")
        self.stdout.write(f"Transactions examinees : {len(candidats)} ; echecs : {echecs}.")
        if echecs:
            raise CommandError("Certains paiements restent a examiner. Ne pas recreer les factures.")
