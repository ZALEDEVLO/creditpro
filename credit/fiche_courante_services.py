from decimal import Decimal

from django.db.models import F, Q, Sum

from .models import StatutPaiement


ZERO = Decimal("0")


def contexte_fiche_courante(dettes, mouvements):
    """Contexte de consultation, a partir de querysets deja limites a la fiche autorisee.

    Les compteurs et mouvements concernent les dettes non comptabilisees.
    Seule la liste des dettes exige en plus un solde strictement positif.
    Aucune ecriture, aucun changement des proprietes historiques des modeles.
    """
    courantes = dettes.filter(comptabilisee_le__isnull=True)
    mouvements_courants = mouvements.filter(dette__comptabilisee_le__isnull=True)

    total_dettes = courantes.aggregate(total=Sum("montant"))["total"] or ZERO
    total_mouvements = mouvements_courants.filter(
        statut=StatutPaiement.VALIDE,
    ).aggregate(total=Sum("montant"))["total"] or ZERO

    dettes_a_regler = courantes.annotate(
        montant_valide_courant=Sum(
            "mouvements__montant",
            filter=Q(mouvements__statut=StatutPaiement.VALIDE),
            default=ZERO,
        ),
    ).annotate(
        solde_fiche_courant=F("montant") - F("montant_valide_courant"),
    ).filter(solde_fiche_courant__gt=ZERO)

    return {
        "dettes": dettes_a_regler,
        "mouvements": mouvements_courants,
        "total_dettes_courantes": total_dettes,
        "total_mouvements_courants": total_mouvements,
        "reste_courant": total_dettes - total_mouvements,
    }
