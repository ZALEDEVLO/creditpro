from collections import Counter

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Count, Exists, OuterRef
from django.utils import timezone

from credit.abonnement_services import (
    _verifier_date,
    attribuer_essai_gratuit,
    calculer_dates_abonnement,
    etat_abonnement,
    lire_parametres_abonnement,
)
from credit.models import (
    Abonnement,
    OffreAbonnement,
    Proprietaire,
    TypeOffreAbonnement,
)


class Command(BaseCommand):
    help = (
        "Simule ou applique le rattrapage des essais depuis "
        "la date d'inscription des propriétaires."
    )

    requires_migrations_checks = True

    def add_arguments(self, parser):
        modes = parser.add_mutually_exclusive_group()

        modes.add_argument(
            "--appliquer",
            action="store_true",
            help="Enregistre les périodes d'essai éligibles.",
        )

        modes.add_argument(
            "--dry-run",
            action="store_true",
            help="Simulation sans écriture, également utilisée par défaut.",
        )

        parser.add_argument(
            "--proprietaire-id",
            type=int,
            default=None,
            help="Limite le traitement à un propriétaire précis.",
        )

    def _lire_configuration(self):
        try:
            parametres = lire_parametres_abonnement()
            parametres.full_clean()
        except ValidationError as erreur:
            raise CommandError(
                "Configuration des abonnements invalide : "
                + " ".join(erreur.messages)
            ) from None

        if not parametres.essai_active:
            raise CommandError(
                "Les nouveaux essais sont désactivés. "
                "Aucun rattrapage n'a été effectué."
            )

        try:
            offre = OffreAbonnement.objects.get(
                code="essai",
                type_offre=TypeOffreAbonnement.ESSAI,
                active=True,
            )
        except OffreAbonnement.DoesNotExist:
            raise CommandError(
                "L'offre d'essai gratuite et active est introuvable."
            ) from None

        try:
            offre.full_clean()
        except ValidationError as erreur:
            raise CommandError(
                "Offre d'essai invalide : "
                + " ".join(erreur.messages)
            ) from None

        return parametres, offre

    def _verifier_absence_doublons(self, proprietaire_id):
        essais = Abonnement.objects.filter(
            type_offre_applique=TypeOffreAbonnement.ESSAI,
        )

        if proprietaire_id is not None:
            essais = essais.filter(
                proprietaire_id=proprietaire_id,
            )

        doublons = list(
            essais
            .order_by()
            .values("proprietaire_id")
            .annotate(nombre=Count("pk"))
            .filter(nombre__gt=1)
        )

        if doublons:
            identifiants = ", ".join(
                str(ligne["proprietaire_id"])
                for ligne in doublons
            )

            raise CommandError(
                "Plusieurs essais existent déjà pour les propriétaires : "
                f"{identifiants}. Corrigez cet historique avant le rattrapage."
            )

    def _motif_exclusion(self, proprietaire, maintenant):
        if proprietaire.essai_present:
            return "essai_deja_present"

        if proprietaire.historique_present:
            return "historique_deja_present"

        utilisateur = proprietaire.utilisateur

        if not proprietaire.actif:
            return "espace_inactif"

        if not utilisateur.is_active:
            return "compte_inactif"

        if utilisateur.is_staff or utilisateur.is_superuser:
            return "compte_administratif"

        if not proprietaire.email_est_verifie:
            return "email_non_verifie"

        try:
            _verifier_date(proprietaire.cree_le)
        except ValidationError:
            return "date_inscription_invalide"

        if proprietaire.cree_le > maintenant:
            return "inscription_future"

        return None

    def _afficher_periode(
        self,
        *,
        prefixe,
        proprietaire_id,
        debut,
        echeance,
        fin_grace,
        etat,
    ):
        self.stdout.write(
            f"{prefixe} propriétaire #{proprietaire_id} | "
            f"début={debut.isoformat()} | "
            f"échéance={echeance.isoformat()} | "
            f"fin_grâce={fin_grace.isoformat()} | "
            f"état={etat}"
        )

    def handle(self, *args, **options):
        appliquer = options["appliquer"]
        proprietaire_id = options["proprietaire_id"]
        maintenant = timezone.now()

        if proprietaire_id is not None:
            if proprietaire_id < 1:
                raise CommandError(
                    "L'identifiant du propriétaire doit être positif."
                )

            if not Proprietaire.objects.filter(
                pk=proprietaire_id,
            ).exists():
                raise CommandError(
                    f"Le propriétaire #{proprietaire_id} n'existe pas."
                )

        parametres, offre = self._lire_configuration()

        self._verifier_absence_doublons(
            proprietaire_id,
        )

        historique = Abonnement.objects.filter(
            proprietaire_id=OuterRef("pk"),
        )

        proprietaires = (
            Proprietaire.objects
            .select_related("utilisateur")
            .annotate(
                essai_present=Exists(
                    historique.filter(
                        type_offre_applique=TypeOffreAbonnement.ESSAI,
                    )
                ),
                historique_present=Exists(historique),
            )
            .order_by("pk")
        )

        if proprietaire_id is not None:
            proprietaires = proprietaires.filter(
                pk=proprietaire_id,
            )

        # Matérialise la sélection avant les écritures.
        # Aucun propriétaire créé pendant le traitement
        # n'est ajouté à cette exécution.
        proprietaires = list(proprietaires)

        mode = "APPLICATION" if appliquer else "SIMULATION"

        self.stdout.write(f"Mode : {mode}")
        self.stdout.write(
            f"Essai : {parametres.duree_essai_jours} jours | "
            f"Grâce : {parametres.duree_grace_effective_jours} jours"
        )
        self.stdout.write(
            "Le début est toujours la date d'inscription enregistrée."
        )

        compteurs = Counter()
        exclusions = Counter()

        for proprietaire in proprietaires:
            compteurs["examines"] += 1

            motif = self._motif_exclusion(
                proprietaire,
                maintenant,
            )

            if motif is not None:
                exclusions[motif] += 1

                if options["verbosity"] >= 2:
                    self.stdout.write(
                        f"IGNORÉ propriétaire #{proprietaire.pk} : {motif}"
                    )

                continue

            compteurs["eligibles"] += 1

            if not appliquer:
                echeance, fin_grace = calculer_dates_abonnement(
                    TypeOffreAbonnement.ESSAI,
                    proprietaire.cree_le,
                    parametres=parametres,
                )

                periode_simulee = Abonnement(
                    proprietaire=proprietaire,
                    offre=offre,
                    nom_offre_applique=offre.nom,
                    type_offre_applique=offre.type_offre,
                    prix_applique=offre.prix,
                    debut_le=proprietaire.cree_le,
                    echeance_le=echeance,
                    fin_grace_le=fin_grace,
                )

                etat = etat_abonnement(
                    periode_simulee,
                    maintenant,
                    parametres=parametres,
                )

                compteurs["simules"] += 1

                self._afficher_periode(
                    prefixe="À CRÉER",
                    proprietaire_id=proprietaire.pk,
                    debut=proprietaire.cree_le,
                    echeance=echeance,
                    fin_grace=fin_grace,
                    etat=etat,
                )

                continue

            try:
                abonnement, cree = attribuer_essai_gratuit(
                    proprietaire_id=proprietaire.pk,
                )
            except ValidationError as erreur:
                compteurs["refuses"] += 1

                self.stderr.write(
                    f"REFUS propriétaire #{proprietaire.pk} : "
                    + " ".join(erreur.messages)
                )

                continue

            if not cree:
                compteurs["existants_retrouves"] += 1

                self.stdout.write(
                    f"CONSERVÉ propriétaire #{proprietaire.pk} : "
                    "un essai existe déjà."
                )

                continue

            compteurs["crees"] += 1

            etat = etat_abonnement(
                abonnement,
                maintenant=timezone.now(),
                parametres=parametres,
            )

            self._afficher_periode(
                prefixe="CRÉÉ",
                proprietaire_id=proprietaire.pk,
                debut=abonnement.debut_le,
                echeance=abonnement.echeance_le,
                fin_grace=abonnement.fin_grace_le,
                etat=etat,
            )

        self.stdout.write("")
        self.stdout.write(
            f"Examinés : {compteurs['examines']} | "
            f"Éligibles : {compteurs['eligibles']} | "
            f"Simulés : {compteurs['simules']} | "
            f"Créés : {compteurs['crees']} | "
            f"Existants retrouvés : {compteurs['existants_retrouves']} | "
            f"Refusés : {compteurs['refuses']}"
        )

        for motif, nombre in sorted(exclusions.items()):
            self.stdout.write(
                f"Ignorés — {motif} : {nombre}"
            )

        if not appliquer:
            self.stdout.write(
                "Simulation terminée : aucune donnée modifiée."
            )
        elif compteurs["refuses"]:
            raise CommandError(
                "Rattrapage partiel : certaines attributions ont été refusées. "
                "Les périodes déjà créées sont conservées. "
                "Corrigez les refus puis relancez la commande."
            )
        else:
            self.stdout.write(
                self.style.SUCCESS(
                    "Rattrapage terminé."
                )
            )