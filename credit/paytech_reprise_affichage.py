"""Contexte PayTech en lecture seule, sans creation de commande ni reseau."""
from django.core.exceptions import ImproperlyConfigured

from .models import TransactionAbonnement
from .paytech_configuration import environnement_configure
from .paytech_reprise_services import commande_correspondante, evaluer_historique


def contexte_reprise_paytech(paiement):
    resultat = dict(
        reprise_disponible=False, reprise_risque=False, reprise_message="",
        tentative_recente=None, tentatives_commande=[], commande_payee=False,
        tentative_courante=False, paiement_supplementaire=False,
        reprise_bloquante=True, lancement_autorise=False, code_reprise="",
    )
    try:
        environnement = environnement_configure()
    except ImproperlyConfigured:
        resultat.update(reprise_message="Configuration PayTech a examiner.", code_reprise="configuration_paytech_invalide")
        return resultat
    if paiement is None:
        return resultat
    if paiement.prestataire != "paytech" or paiement.environnement != environnement:
        resultat.update(reprise_message="Ce paiement n'appartient pas au parcours PayTech configure.", code_reprise="parcours_incompatible")
        return resultat
    commande = paiement.commande if paiement.commande_id else None
    if not commande_correspondante(paiement, commande):
        resultat.update(reprise_message="La commande necessite un examen.", code_reprise="conditions_commande_incoherentes")
        return resultat
    essais = list(TransactionAbonnement.objects.filter(commande_id=commande.pk).order_by("cree_le", "pk")) if commande else [paiement]
    action, code = evaluer_historique(essais, commande)
    if not essais:
        resultat.update(reprise_message="L'historique necessite un examen.", code_reprise=code)
        return resultat
    derniere = essais[-1]
    payee = bool(commande and commande.abonnement_id) or any(
        t.statut == "payee" or t.paiement_confirme_le is not None or t.abonnement_id is not None for t in essais
    )
    saine = action in ("utiliser_preparation", "continuer")
    resultat.update(
        tentative_recente=derniere, tentatives_commande=essais,
        commande_payee=payee, tentative_courante=derniere.pk == paiement.pk,
        reprise_risque=any(t.creation_resultat_incertain or t.statut == "creation_en_cours" for t in essais),
        paiement_supplementaire=bool(
            commande and commande.abonnement_id and not paiement.abonnement_id and paiement.statut == "payee"
        ),
        reprise_disponible=saine and derniere.pk != paiement.pk,
        reprise_bloquante=not saine,
        lancement_autorise=action == "utiliser_preparation" and derniere.pk == paiement.pk,
        code_reprise=code,
        reprise_message=(
            "Un paiement est deja confirme pour cet achat. Ne payez pas de nouveau."
            if payee else
            "Un rapprochement est necessaire avant tout nouvel essai de paiement."
            if not saine else
            "Une tentative plus recente existe : utiliser celle-ci."
            if derniere.pk != paiement.pk else ""
        ),
    )
    return resultat
