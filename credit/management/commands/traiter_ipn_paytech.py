"""Rapprochement differe PayTech. Sans --appliquer : lecture seule."""
from django.core.exceptions import ImproperlyConfigured
from django.core.management.base import BaseCommand, CommandError

from credit.models import EvenementIPNAbonnement
from credit.paytech_ipn_services import exiger_traitement_production, traiter_evenement_paytech


class Command(BaseCommand):
    help = "Inspecte ou traite la file IPN PayTech de production ; aucun nouveau paiement."

    def add_arguments(self, parser):
        parser.add_argument("--appliquer", action="store_true", help="Consulter PayTech et appliquer les confirmations/attributions autorisees.")
        parser.add_argument("--limite", type=int, default=20)

    def handle(self, *args, **options):
        limite = options["limite"]
        if not 1 <= limite <= 200:
            raise CommandError("La limite doit etre comprise entre 1 et 200.")
        if options["appliquer"]:
            try:
                exiger_traitement_production()
            except ImproperlyConfigured:
                raise CommandError("Traitement PayTech de production non active. Aucun rapprochement lance.") from None
        selection = EvenementIPNAbonnement.objects.filter(
            transaction__prestataire="paytech", transaction__environnement="production",
            resultat__in=("a_traiter", "a_verifier"),
        ).order_by("recu_le", "pk")
        identifiants = list(selection.values_list("pk", flat=True)[:limite])
        self.stdout.write("Evenements selectionnes : " + str(len(identifiants)))
        if not options["appliquer"]:
            self.stdout.write("LECTURE SEULE : aucune API, confirmation, attribution ou facture.")
            return
        bilan = {"traite": 0, "sans_effet": 0, "differe": 0, "a_verifier": 0, "erreur_interne": 0}
        for identifiant in identifiants:
            try:
                resultat = traiter_evenement_paytech(evenement_id=identifiant)
                bilan[resultat["etat"]] += 1
            except Exception:
                # Aucun detail d'exception ni identifiant sensible dans la sortie.
                # La ligne demeure eligible si la finalisation n'a pas abouti.
                bilan["erreur_interne"] += 1
        for nom, nombre in bilan.items():
            self.stdout.write(nom + " : " + str(nombre))
        if bilan["erreur_interne"]:
            raise CommandError("Traitement incomplet ; examiner localement sans partager de secrets.")
