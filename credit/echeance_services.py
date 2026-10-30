from datetime import date, datetime, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Case, F, IntegerField, Q, Sum, Value, When
from django.shortcuts import get_object_or_404
from django.utils import timezone

from .models import Dette, DetteFournisseur, StatutPaiement


ZERO = Decimal("0")
CHOIX_ECHEANCE = (
    ("", "Toutes les échéances"),
    ("retard", "En retard"),
    ("aujourdhui", "Aujourd’hui"),
    ("sept_jours", "Dans les 7 prochains jours"),
    ("a_venir", "À venir"),
    ("sans_echeance", "Sans échéance"),
)


def avec_solde_echeance(dettes):
    return dettes.annotate(
        montant_regle_echeance=Sum(
            "mouvements__montant",
            filter=Q(mouvements__statut=StatutPaiement.VALIDE), default=ZERO,
        ),
    ).annotate(solde_echeance=F("montant") - F("montant_regle_echeance"))


def filtrer_echeance(dettes, code, aujourd_hui=None):
    if code not in dict(CHOIX_ECHEANCE) or not code:
        return dettes
    aujourd_hui = aujourd_hui or timezone.localdate()
    dettes = avec_solde_echeance(dettes).filter(
        comptabilisee_le__isnull=True, solde_echeance__gt=ZERO,
    )
    if code == "retard":
        return dettes.filter(date_echeance__lt=aujourd_hui)
    if code == "aujourdhui":
        return dettes.filter(date_echeance=aujourd_hui)
    if code == "sept_jours":
        return dettes.filter(date_echeance__gt=aujourd_hui, date_echeance__lte=aujourd_hui + timedelta(days=7))
    if code == "a_venir":
        return dettes.filter(date_echeance__gt=aujourd_hui)
    return dettes.filter(date_echeance__isnull=True)


def contexte_echeances(proprietaire):
    aujourd_hui = timezone.localdate()
    blocs = []
    for circuit, modele, relation, titre, liste, detail, paiement in (
        ("client", Dette, "client", "Encaissements à préparer", "credit:dette_liste", "credit:dette_detail", "credit:paiement_creer"),
        ("fournisseur", DetteFournisseur, "fournisseur", "Paiements fournisseurs à préparer", "credit:dette_fournisseur_liste", "credit:dette_fournisseur_detail", "credit:reglement_fournisseur_creer"),
    ):
        dettes = modele.objects.filter(**{relation + "__proprietaire": proprietaire})
        indicateurs = []
        for code, libelle in (("retard", "En retard"), ("aujourdhui", "Aujourd’hui"), ("sept_jours", "7 prochains jours"), ("sans_echeance", "Sans échéance")):
            selection = filtrer_echeance(dettes, code, aujourd_hui)
            montant = selection.aggregate(total=Sum("solde_echeance"))["total"] or ZERO
            indicateurs.append({"code": code, "libelle": libelle, "montant": montant})
        prioritaires = avec_solde_echeance(dettes).filter(
            comptabilisee_le__isnull=True, solde_echeance__gt=ZERO,
        ).annotate(echeance_sans_date=Case(
            When(date_echeance__isnull=True, then=Value(1)), default=Value(0), output_field=IntegerField(),
        )).select_related(relation).order_by("echeance_sans_date", "date_echeance", "date", "pk")[:5]
        lignes = [{"dette": d, "tiers": getattr(d, relation)} for d in prioritaires]
        blocs.append({"circuit": circuit, "titre": titre, "liste": liste, "detail": detail,
                      "paiement": paiement, "indicateurs": indicateurs, "lignes": lignes})
    return {"date_reference": aujourd_hui, "blocs": blocs}


@transaction.atomic
def modifier_echeance(*, proprietaire_id, dette_id, circuit, date_echeance):
    if circuit == "client":
        from .paiement_services import _verifier_proprietaire
        modele, relation = Dette, "client"
    elif circuit == "fournisseur":
        from .reglement_fournisseur_services import _verifier_proprietaire
        modele, relation = DetteFournisseur, "fournisseur"
    else:
        raise ValidationError("Circuit de dette invalide.")
    proprietaire = _verifier_proprietaire(proprietaire_id)
    dette = get_object_or_404(modele.objects.select_for_update(), pk=dette_id,
                            **{relation + "__proprietaire": proprietaire})
    if dette.comptabilisee_le is not None:
        raise ValidationError("Une dette comptabilisée ne peut plus changer d’échéance.")
    if date_echeance is not None and (not isinstance(date_echeance, date) or isinstance(date_echeance, datetime)):
        raise ValidationError("Date d’échéance invalide.")
    dette.date_echeance = date_echeance
    dette.full_clean()
    dette.save(update_fields=["date_echeance", "modifie_le"])
    return dette
