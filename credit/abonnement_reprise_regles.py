"""Decisions de reprise pures. Aucun reseau, aucune ecriture.

Les arguments doivent provenir des services serveur, jamais du formulaire brut.
Ce module ne prouve aucun paiement et n'attribue aucun abonnement.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class DecisionReprise:
    action: str
    motif: str
    risque_double_paiement: bool = False


def decider_reprise(*, statut, commande_payee=False, paiement_confirme=False,
                   a_verifier=False, creation_incertaine=False,
                   lien_valide=False, age_tentative_secondes=0,
                   nombre_tentatives=1, risque_accepte=False,
                   delai_incertain_secondes=600, maximum_tentatives=5):
    """Politique initiale : 10 minutes pour l'incertitude, 5 essais/commande.

    Ces seuils sont des choix applicatifs configurables, pas des delais
    garantis par PayDunya. Un ancien lien peut rester payable apres le delai.
    L'acceptation du risque doit etre validee dans une action POST protegee.
    Les verrous et le comptage en base appartiennent au service appelant.
    """
    statuts = {"preparee", "creation_en_cours", "en_attente", "payee", "echouee", "annulee"}
    if statut not in statuts:
        raise ValueError("Statut inconnu.")
    for valeur in (age_tentative_secondes, nombre_tentatives, delai_incertain_secondes, maximum_tentatives):
        if type(valeur) is not int or valeur < 0:
            raise ValueError("Les compteurs et delais doivent etre des entiers positifs ou nuls.")
    if maximum_tentatives < 1 or delai_incertain_secondes < 1:
        raise ValueError("Les limites doivent etre strictement positives.")
    for valeur in (commande_payee, paiement_confirme, a_verifier,
                   creation_incertaine, lien_valide, risque_accepte):
        if type(valeur) is not bool:
            raise ValueError("Les indicateurs doivent etre des booleens serveur.")

    if commande_payee or paiement_confirme or statut == "payee":
        return DecisionReprise("verifier_attribution", "paiement_deja_confirme")

    if statut == "en_attente" and lien_valide and not a_verifier and not creation_incertaine:
        return DecisionReprise("continuer", "facture_connue_en_attente")

    if statut == "preparee" and not a_verifier and not creation_incertaine:
        return DecisionReprise("utiliser_preparation", "tentative_jamais_lancee")

    if a_verifier and not creation_incertaine:
        return DecisionReprise("examiner", "anomalie_a_rapprocher")

    if statut == "en_attente" and not creation_incertaine:
        return DecisionReprise("examiner", "facture_en_attente_non_reutilisable")

    if creation_incertaine or statut == "creation_en_cours":
        if age_tentative_secondes < delai_incertain_secondes:
            return DecisionReprise("attendre", "creation_recente_ou_incertaine", True)
        if nombre_tentatives >= maximum_tentatives:
            return DecisionReprise("examiner", "limite_tentatives_atteinte", True)
        if not risque_accepte:
            return DecisionReprise("confirmer_risque", "ancienne_facture_possiblement_payable", True)
        return DecisionReprise("nouvelle_tentative", "reprise_incertaine_explicitement_acceptee", True)

    if statut in {"echouee", "annulee"}:
        if nombre_tentatives >= maximum_tentatives:
            return DecisionReprise("examiner", "limite_tentatives_atteinte")
        return DecisionReprise("nouvelle_tentative", "etat_final_verifie_par_le_service")

    return DecisionReprise("examiner", "etat_non_repris_automatiquement")
