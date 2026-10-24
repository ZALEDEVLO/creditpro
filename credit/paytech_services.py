"""Creation PayTech sans ecriture en base ni attribution.

Un appel peut creer une facture. L'orchestrateur doit d'abord reserver
et persister la tentative. Aucune relance automatique n'est effectuee.
Ne pas appeler directement depuis un navigateur ou une commande de test reel.
Les exceptions ne contiennent ni reponse brute, ni cles, ni URL de paiement.
"""
import json
import re
from decimal import Decimal, InvalidOperation
from uuid import UUID

import httpx
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import connection

from .paytech_configuration import (
    API_BASE, environnement_api, headers_api, verifier_urls,
)

MAX_REPONSE = 131072


class ErreurPayTech(Exception):
    def __init__(
        self, code, *, creation_incertaine=True, http_prestataire=None,
        succes_prestataire=None, token_recupere=None,
    ):
        super().__init__(code)
        self.code = code
        self.creation_incertaine = creation_incertaine
        self.http_prestataire = http_prestataire
        self.succes_prestataire = succes_prestataire
        # Pour rapprochement interne seulement ; ne pas journaliser le token.
        self.token_recupere = token_recupere


def token_valide(token):
    # Politique locale conservative, pas une specification de longueur PayTech.
    return isinstance(token, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,255}", token) is not None


def lien_paiement(token):
    if not token_valide(token):
        raise ValidationError("Reference PayTech invalide.")
    return "https://paytech.sn/payment/checkout/" + token


def _montant_entier(valeur):
    if isinstance(valeur, bool) or not isinstance(valeur, (str, int, float, Decimal)):
        raise ValidationError("Montant invalide.")
    try:
        montant = Decimal(str(valeur))
    except (InvalidOperation, ValueError):
        raise ValidationError("Montant invalide.") from None
    if (
        not montant.is_finite() or montant < 1
        or montant > Decimal("99999999999999")
        or montant != montant.to_integral_value()
    ):
        raise ValidationError("Le montant doit etre un entier FCFA valide.")
    return int(montant)


def _objet_sans_doublons(paires):
    resultat = {}
    for cle, valeur in paires:
        if cle in resultat:
            raise ValueError("cle_dupliquee")
        resultat[cle] = valeur
    return resultat


def creer_demande_paiement(
    *, transaction_id, montant, nom_offre,
    ipn_url, success_url, cancel_url,
    devise="XOF", moyen_paiement="",
):
    """Un POST cree une nouvelle demande : ne pas rappeler automatiquement.

    Le succes de cette fonction prouve seulement l'obtention du checkout,
    jamais le paiement ni le droit d'attribuer un abonnement.
    """
    headers = headers_api()
    if connection.in_atomic_block or not connection.get_autocommit():
        raise ImproperlyConfigured("L'appel PayTech doit etre effectue hors transaction de base.")
    try:
        reference = str(UUID(str(transaction_id)))
    except (ValueError, TypeError, AttributeError):
        raise ValidationError("Reference locale invalide.") from None
    prix = _montant_entier(montant)
    if not isinstance(nom_offre, str) or not nom_offre.strip() or len(nom_offre) > 100:
        raise ValidationError("Nom d'offre invalide.")
    if devise != "XOF":
        raise ValidationError("Seule la devise XOF est autorisee.")
    canaux = {"": "", "wave": "Wave", "orange_money": "Orange Money"}
    if not isinstance(moyen_paiement, str) or moyen_paiement not in canaux:
        raise ValidationError("Moyen de paiement invalide.")
    verifier_urls(ipn_url, success_url, cancel_url)
    payload = {
        "item_name": nom_offre.strip(),
        "item_price": prix,
        "currency": "XOF",
        "ref_command": reference,
        "command_name": "Abonnement CreditPro - " + nom_offre.strip(),
        "env": environnement_api(),
        "ipn_url": ipn_url,
        "success_url": success_url,
        "cancel_url": cancel_url,
        "custom_field": json.dumps(
            {"transaction_abonnement_id": reference}, separators=(",", ":"),
        ),
        "target_payment": canaux[moyen_paiement],
    }
    try:
        with httpx.Client(
            timeout=httpx.Timeout(20.0, connect=10.0),
            follow_redirects=False, trust_env=False, verify=True,
        ) as client:
            reponse = client.request(
                "POST", API_BASE + "/payment/request-payment",
                headers=headers, json=payload,
            )
    except httpx.RequestError:
        raise ErreurPayTech("reseau_indisponible") from None
    http = reponse.status_code
    if len(reponse.content) > MAX_REPONSE:
        raise ErreurPayTech("reponse_trop_volumineuse", http_prestataire=http)
    try:
        donnees = reponse.json(object_pairs_hook=_objet_sans_doublons)
    except (ValueError, UnicodeError, RecursionError):
        raise ErreurPayTech("json_invalide", http_prestataire=http) from None
    if not isinstance(donnees, dict):
        raise ErreurPayTech("structure_invalide", http_prestataire=http)
    token = donnees.get("token")
    token_recupere = token if token_valide(token) else None
    succes = donnees.get("success")
    succes_filtre = succes if type(succes) is int and -9999 <= succes <= 9999 else None
    if http not in (200, 201) or type(succes) is not int or succes != 1:
        raise ErreurPayTech(
            "reponse_non_acceptee", http_prestataire=http,
            succes_prestataire=succes_filtre, token_recupere=token_recupere,
        )
    if token_recupere is None:
        raise ErreurPayTech("token_creation_inattendu", http_prestataire=http, succes_prestataire=1)
    attendu = lien_paiement(token)
    url = donnees.get("redirect_url", donnees.get("redirectUrl"))
    if url != attendu or ("redirectUrl" in donnees and donnees["redirectUrl"] != attendu):
        raise ErreurPayTech(
            "lien_creation_inattendu", http_prestataire=http,
            succes_prestataire=1, token_recupere=token,
        )
    return {"token": token, "url_paiement": url, "success": 1}
