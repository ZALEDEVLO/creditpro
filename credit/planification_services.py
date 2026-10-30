import uuid
from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F, Q, Sum
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone

from .models import AffectationPrevision, Dette, DetteFournisseur, PrevisionVersement, StatutPaiement
from .echeance_services import avec_solde_echeance

ZERO = Decimal("0")


def configuration(circuit):
    if circuit == "client":
        return Dette, "client", "dette_client", "credit:client_detail", "credit:paiement_detail"
    if circuit == "fournisseur":
        return DetteFournisseur, "fournisseur", "dette_fournisseur", "credit:fournisseur_detail", "credit:reglement_fournisseur_detail"
    raise Http404("Circuit introuvable.")


def previsions_autorisees(proprietaire):
    return PrevisionVersement.objects.filter(Q(dette_client__client__proprietaire=proprietaire) | Q(dette_fournisseur__fournisseur__proprietaire=proprietaire))


def prevision_autorisee(proprietaire, pk):
    return get_object_or_404(previsions_autorisees(proprietaire).select_related("dette_client__client", "dette_fournisseur__fournisseur"), pk=pk)


def _uuid(valeur):
    try:
        return uuid.UUID(str(valeur))
    except (ValueError, TypeError, AttributeError):
        raise ValidationError("Identifiant de validation invalide.") from None


def _verrouiller(proprietaire_id, circuit, dette_id):
    from .paiement_services import _verifier_proprietaire
    proprietaire = _verifier_proprietaire(proprietaire_id)
    modele, relation, champ, _, _ = configuration(circuit)
    dette = get_object_or_404(modele.objects.select_for_update(), pk=dette_id, **{relation + "__proprietaire": proprietaire})
    return proprietaire, dette, champ


def _prevision_verrouillee(proprietaire_id, prevision_id):
    p = prevision_autorisee(proprietaire_id, prevision_id)
    _, dette, _ = _verrouiller(proprietaire_id, p.circuit, p.dette.pk)
    return get_object_or_404(PrevisionVersement.objects.select_for_update(), pk=p.pk), dette


def _total_restant(dette, champ, exclure=None):
    qs = PrevisionVersement.objects.filter(**{champ: dette}, annule_le__isnull=True)
    if exclure is not None:
        qs = qs.exclude(pk=exclure)
    return sum((p.reste_prevu for p in qs), ZERO)


def _controler_ouverte(p, dette):
    if p.annule_le is not None or p.reste_prevu <= ZERO:
        raise ValidationError("Cette prévision est annulée ou déjà réalisée.")
    if dette.comptabilisee_le is not None or dette.solde <= ZERO:
        raise ValidationError("La dette n’a plus de solde disponible. Révisez ou annulez la prévision.")


def _version(p, version):
    if version is not None and version != p.modifie_le.isoformat():
        raise ValidationError("Cette prévision a changé. Rechargez la fiche.")


def _evenement(p, action, **donnees):
    p.historique = [*p.historique, {"action": action, "date": timezone.now().isoformat(), **donnees}]


@transaction.atomic
def creer_prevision(*, proprietaire_id, circuit, dette_id, montant_prevu, date_prevue, mode_envisage="", note="", cle_creation=None):
    _, dette, champ = _verrouiller(proprietaire_id, circuit, dette_id)
    cle = _uuid(cle_creation) if cle_creation is not None else uuid.uuid4()
    ancienne = PrevisionVersement.objects.filter(cle_creation=cle).first()
    if ancienne:
        if ancienne.circuit != circuit or ancienne.dette.pk != dette.pk:
            raise ValidationError("Identifiant de création déjà utilisé.")
        return ancienne
    if dette.comptabilisee_le is not None or dette.solde <= ZERO:
        raise ValidationError("Cette dette n’a plus de solde à planifier.")
    p = PrevisionVersement(**{champ: dette}, montant_prevu=montant_prevu, date_prevue=date_prevue, mode_envisage=mode_envisage, note=note, cle_creation=cle)
    p.full_clean()
    if p.montant_prevu + _total_restant(dette, champ) > dette.solde:
        raise ValidationError("Le cumul des prévisions dépasse le solde disponible de la dette.")
    _evenement(p, "Création", date_prevue=p.date_prevue.isoformat(), montant=str(p.montant_prevu))
    p.save()
    return p


@transaction.atomic
def modifier_prevision(*, proprietaire_id, prevision_id, montant_prevu, date_prevue, mode_envisage="", note="", version=None):
    p, dette = _prevision_verrouillee(proprietaire_id, prevision_id)
    _version(p, version)
    _controler_ouverte(p, dette)
    realise = p.montant_realise
    ancienne_date, ancien_montant = p.date_prevue, p.montant_prevu
    p.montant_prevu, p.date_prevue, p.mode_envisage, p.note = montant_prevu, date_prevue, mode_envisage, note
    p.full_clean()
    if p.montant_prevu < realise:
        raise ValidationError("Le montant prévu ne peut pas être inférieur au montant déjà réalisé.")
    champ = configuration(p.circuit)[2]
    if p.montant_prevu - realise + _total_restant(dette, champ, p.pk) > dette.solde:
        raise ValidationError("Le cumul des prévisions dépasse le solde disponible de la dette.")
    _evenement(p, "Modification", ancienne_date=ancienne_date.isoformat(), date_prevue=p.date_prevue.isoformat(), ancien_montant=str(ancien_montant), montant=str(p.montant_prevu))
    p.save(update_fields=["montant_prevu", "date_prevue", "mode_envisage", "note", "historique", "modifie_le"])
    return p


@transaction.atomic
def reporter_prevision(*, proprietaire_id, prevision_id, date_prevue, version=None):
    p, dette = _prevision_verrouillee(proprietaire_id, prevision_id)
    _version(p, version)
    _controler_ouverte(p, dette)
    ancienne_date = p.date_prevue
    p.date_prevue = date_prevue
    p.full_clean()
    if p.date_prevue <= ancienne_date:
        raise ValidationError("Le report doit être postérieur à la date prévue actuelle.")
    champ = configuration(p.circuit)[2]
    if _total_restant(dette, champ) > dette.solde:
        raise ValidationError("Le planning dépasse le solde disponible. Modifiez les montants avant le report.")
    _evenement(p, "Report", ancienne_date=ancienne_date.isoformat(), date_prevue=p.date_prevue.isoformat())
    p.save(update_fields=["date_prevue", "historique", "modifie_le"])
    return p


@transaction.atomic
def annuler_prevision(*, proprietaire_id, prevision_id, motif, version=None):
    p, dette = _prevision_verrouillee(proprietaire_id, prevision_id)
    if p.annule_le is not None:
        return p
    _version(p, version)
    if p.reste_prevu <= ZERO:
        raise ValidationError("Une prévision entièrement réalisée ne peut pas être annulée.")
    if not isinstance(motif, str) or not 3 <= len(motif.strip()) <= 2000:
        raise ValidationError("Indiquez un motif de 3 à 2 000 caractères.")
    p.annule_le, p.motif_annulation = timezone.now(), motif.strip()
    _evenement(p, "Annulation", motif=p.motif_annulation)
    p.full_clean()
    p.save(update_fields=["annule_le", "motif_annulation", "historique", "modifie_le"])
    return p


@transaction.atomic
def enregistrer_mouvement_prevu(*, proprietaire_id, prevision_id, cle_validation, montant, date_paiement, mode_paiement, reference="", note_interne="", version=None):
    p, dette = _prevision_verrouillee(proprietaire_id, prevision_id)
    cle = _uuid(cle_validation)
    affectation = AffectationPrevision.objects.filter(cle_validation=cle).select_related("paiement", "reglement").first()
    if affectation:
        if affectation.prevision_id != p.pk:
            raise ValidationError("Validation déjà utilisée pour une autre prévision.")
        return affectation.paiement or affectation.reglement
    _version(p, version)
    _controler_ouverte(p, dette)
    try:
        montant = Decimal(str(montant))
    except Exception:
        raise ValidationError("Montant invalide.") from None
    if not montant.is_finite() or montant <= ZERO or montant != montant.to_integral_value():
        raise ValidationError("Le montant doit être un entier positif de FCFA.")
    if montant > p.reste_prevu:
        raise ValidationError("Le montant dépasse le reste à réaliser de cette prévision.")
    champ = configuration(p.circuit)[2]
    if _total_restant(dette, champ) > dette.solde:
        raise ValidationError("Le planning dépasse le solde disponible. Révisez les prévisions avant de valider.")
    if p.circuit == "client":
        from .paiement_services import enregistrer_encaissement
        service, lien = enregistrer_encaissement, "paiement"
    else:
        from .reglement_fournisseur_services import enregistrer_reglement_fournisseur
        service, lien = enregistrer_reglement_fournisseur, "reglement"
    mouvement = service(proprietaire_id=proprietaire_id, dette_id=dette.pk, montant=montant, date_paiement=date_paiement, mode_paiement=mode_paiement, reference=reference, note_interne=note_interne)
    affectation = AffectationPrevision(prevision=p, cle_validation=cle, **{lien: mouvement})
    affectation.full_clean()
    affectation.save()
    _evenement(p, "Mouvement validé", mouvement=mouvement.numero, montant=str(mouvement.montant))
    p.save(update_fields=["historique", "modifie_le"])
    return mouvement


def enrichir_previsions(qs):
    qs = qs.select_related("dette_client__client", "dette_fournisseur__fournisseur").annotate(
        realise_clients=Sum("affectations__paiement__montant", filter=Q(affectations__paiement__statut=StatutPaiement.VALIDE), default=ZERO),
        realise_fournisseurs=Sum("affectations__reglement__montant", filter=Q(affectations__reglement__statut=StatutPaiement.VALIDE), default=ZERO),
    ).annotate(realise_calcule=F("realise_clients") + F("realise_fournisseurs"))
    lignes = list(qs)
    soldes = {}
    for circuit, modele, champ in (("client", Dette, "dette_client_id"), ("fournisseur", DetteFournisseur, "dette_fournisseur_id")):
        ids = {getattr(p, champ) for p in lignes if getattr(p, champ)}
        for d in avec_solde_echeance(modele.objects.filter(pk__in=ids)):
            soldes[(circuit, d.pk)] = (d.solde_echeance, d.comptabilisee_le)
    totaux = {}
    for p in lignes:
        cle = (p.circuit, p.dette.pk)
        if p.annule_le is None:
            totaux[cle] = totaux.get(cle, ZERO) + p.reste_prevu
    for p in lignes:
        cle = (p.circuit, p.dette.pk)
        solde, comptabilisee = soldes[cle]
        p.a_revoir = p.annule_le is None and p.reste_prevu > ZERO and (comptabilisee is not None or solde <= ZERO or totaux.get(cle, ZERO) > solde)
        p.modifiable = p.annule_le is None and p.reste_prevu > ZERO and comptabilisee is None and solde > ZERO
        p.annulable = p.annule_le is None and p.reste_prevu > ZERO
        p.validable = p.modifiable and not p.a_revoir
        p.etat_ui = "Annulée" if p.annule_le else "Réalisée" if p.reste_prevu == ZERO else "À revoir" if p.a_revoir else "Partielle" if p.montant_realise > ZERO else "Date dépassée" if p.date_prevue < timezone.localdate() else "Prévue"
        p.tiers = p.dette.client if p.circuit == "client" else p.dette.fournisseur
    return lignes


def contexte_planning_fiche(proprietaire, circuit, fiche):
    champ = configuration(circuit)[2]
    qs = previsions_autorisees(proprietaire).filter(**{champ + "__" + circuit: fiche})
    return {"previsions": enrichir_previsions(qs), "circuit_planning": circuit}


def contexte_planning_tableau(proprietaire):
    lignes = enrichir_previsions(previsions_autorisees(proprietaire))
    jour = timezone.localdate()
    resultat = []
    for circuit, titre in (("client", "Encaissements prévus"), ("fournisseur", "Règlements prévus")):
        groupe = [p for p in lignes if p.circuit == circuit]
        actifs = [p for p in groupe if p.annule_le is None and p.reste_prevu > ZERO and not p.a_revoir]
        indicateurs = []
        for code, libelle, selection in (
            ("retard", "Dates dépassées", [p for p in actifs if p.date_prevue < jour]),
            ("aujourdhui", "Aujourd’hui", [p for p in actifs if p.date_prevue == jour]),
            ("sept_jours", "7 prochains jours", [p for p in actifs if jour < p.date_prevue <= jour + timedelta(days=7)]),
        ):
            indicateurs.append({"libelle": libelle, "montant": sum((p.reste_prevu for p in selection), ZERO)})
        resultat.append({"circuit": circuit, "titre": titre, "indicateurs": indicateurs, "lignes": actifs[:5], "a_revoir": sum(p.a_revoir for p in groupe)})
    return resultat
