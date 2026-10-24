"""Contexte de reprise en lecture seule. Ne cree ni commande ni tentative."""
from django.conf import settings
from django.db.models import Q
from django.utils import timezone
from .models import TransactionAbonnement
from .abonnement_reprise_regles import DecisionReprise, decider_reprise
from .abonnement_reprise_services import _etat_final_verifie, _preparation_saine
from .paydunya_configuration import environnement_configure, mode_configure
from .paydunya_protocol import liens_facture

def contexte_reprise(paiement, *, prestataire='paydunya'):
    if prestataire == 'paytech':
        from .paytech_reprise_affichage import contexte_reprise_paytech
        return contexte_reprise_paytech(paiement)
    resultat = dict(reprise_disponible=False, reprise_risque=False, reprise_message='', tentative_recente=None, tentatives_commande=[], commande_payee=False, tentative_courante=True, paiement_supplementaire=False)
    if prestataire != 'paydunya' or (paiement is not None and paiement.prestataire != 'paydunya'):
        resultat.update(tentative_courante=False, reprise_message='Ce paiement appartient a un autre parcours.')
        return resultat
    if paiement is None or paiement.environnement != environnement_configure():
        return resultat
    if paiement.commande_id:
        commande = paiement.commande
        champs = ('proprietaire_id', 'offre_id', 'nom_offre_applique', 'type_offre_applique', 'montant', 'devise', 'environnement')
        if any((getattr(commande, nom) != getattr(paiement, nom) for nom in champs)):
            resultat.update(tentative_courante=False, reprise_message='La commande necessite un examen.')
            return resultat
        essais = list(TransactionAbonnement.objects.filter(commande_id=paiement.commande_id, proprietaire_id=paiement.proprietaire_id, environnement=paiement.environnement).order_by('cree_le', 'pk'))
        payee = bool(commande.abonnement_id) or any((t.statut == 'payee' or t.paiement_confirme_le is not None or t.abonnement_id is not None for t in essais))
    else:
        essais = [paiement]
        commande = None
        payee = bool(paiement.paiement_confirme_le or paiement.abonnement_id or paiement.statut == 'payee')
    derniere = essais[-1]
    risque = any((t.creation_resultat_incertain or t.statut == 'creation_en_cours' for t in essais))
    resultat.update(tentative_recente=derniere, tentatives_commande=essais, commande_payee=payee, tentative_courante=derniere.pk == paiement.pk, reprise_risque=risque, paiement_supplementaire=paiement.motif_verification.startswith('Paiement supplementaire : ') or bool(commande and commande.abonnement_id and (not paiement.abonnement_id) and (paiement.statut == 'payee')))
    age = max(0, int((timezone.now() - derniere.modifie_le).total_seconds()))
    delai = getattr(settings, 'PAYDUNYA_REPRISE_DELAI_SECONDES', 600)
    maximum = getattr(settings, 'PAYDUNYA_REPRISE_MAX_TENTATIVES', 5)
    try:
        decision = decider_reprise(statut=derniere.statut, commande_payee=payee, paiement_confirme=derniere.paiement_confirme_le is not None, a_verifier=derniere.a_verifier, creation_incertaine=derniere.creation_resultat_incertain, lien_valide=derniere.url_paiement in liens_facture(derniere.reference_prestataire, mode_configure()), age_tentative_secondes=age, nombre_tentatives=len(essais), delai_incertain_secondes=delai, maximum_tentatives=maximum)
        if not payee and any((t.a_verifier and (not t.creation_resultat_incertain) for t in essais)):
            decision = DecisionReprise('examiner', 'anomalie_a_rapprocher')
        if not payee and derniere.statut in {'echouee', 'annulee'} and (not derniere.creation_resultat_incertain) and (not _etat_final_verifie(derniere)):
            decision = DecisionReprise('examiner', 'etat_final_non_verifie')
        if not payee and derniere.statut == 'preparee' and (not _preparation_saine(derniere)):
            decision = DecisionReprise('examiner', 'preparation_incoherente')
        if decision.action == 'nouvelle_tentative' and risque:
            recentes = any(((timezone.now() - t.modifie_le).total_seconds() < delai for t in essais if t.creation_resultat_incertain or t.statut == 'creation_en_cours'))
            decision = DecisionReprise('attendre' if recentes else 'confirmer_risque', 'ancienne_facture_possiblement_payable', True)
        if decision.action in {'nouvelle_tentative', 'confirmer_risque'} and any((t.statut == 'en_attente' and (not t.creation_resultat_incertain) for t in essais[:-1])):
            decision = DecisionReprise('examiner', 'ancienne_facture_en_attente')
    except ValueError:
        decision = DecisionReprise('examiner', 'configuration_reprise_invalide')
    messages = {'attendre': 'Une creation est encore recente. Attendez avant un nouvel essai.', 'confirmer_risque': 'Une ancienne facture peut encore etre payable. Verifiez vos debits et acceptez explicitement le risque avant de reessayer.', 'examiner': 'Cette commande necessite un examen avant une nouvelle tentative.', 'verifier_attribution': 'Un paiement est deja confirme pour cet achat. Ne payez pas de nouveau.'}
    resultat.update(reprise_disponible=decision.action in {'nouvelle_tentative', 'confirmer_risque'}, reprise_message=messages.get(decision.action, ''))
    return resultat
PAYTECH_REPRISE_ROUTAGE_V1 = True
