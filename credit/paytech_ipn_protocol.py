"""Validation locale d'une annonce IPN PayTech, sans effet financier.

Le HMAC documente couvre item_price|ref_command|api_key, pas type_event,
le token, la devise ou l'environnement. Une annonce valide ne suffit pas
pour confirmer un paiement : consultation serveur et rapprochement requis.
Aucun appel reseau, aucune requete ORM, aucune attribution dans ce module.
"""
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
import hashlib
import hmac
import re
from uuid import UUID

from django.core.exceptions import ValidationError

from .paytech_configuration import environnement_api, headers_api
from .paytech_services import token_valide


@dataclass(frozen=True)
class AnnoncePayTech:
    type_event: str
    transaction_id: UUID
    montant: Decimal
    devise: str
    environnement: str
    token: str = field(repr=False)


def _refuser(code):
    raise ValidationError("Notification PayTech non acceptee.", code=code)


def _montant_et_texte(valeur):
    # XOF entier : on conserve exactement le texte signe si c'est une chaine.
    if type(valeur) is int:
        texte = str(valeur)
    elif isinstance(valeur, str):
        texte = valeur
    else:
        _refuser("montant_ipn_invalide")
    if not re.fullmatch(r"[0-9]{1,14}", texte):
        _refuser("montant_ipn_invalide")
    montant = Decimal(texte)
    if montant <= 0 or montant > Decimal("99999999999999"):
        _refuser("montant_ipn_invalide")
    return montant, texte


def analyser_notification_paytech(donnees):
    """Retourne une annonce authentifiee sur ses champs signes uniquement.

    NE PAS utiliser directement type_event pour marquer une transaction payee.
    Les hash SHA256 statiques des cles ne remplacent pas le HMAC exige ici.
    custom_field et client_phone ne sont ni interpretes ni conserves.
    """
    if not isinstance(donnees, Mapping):
        _refuser("structure_ipn_invalide")
    if len(donnees) > 80:
        _refuser("structure_ipn_invalide")
    if hasattr(donnees, "getlist"):
        for cle in donnees.keys():
            if len(donnees.getlist(cle)) != 1:
                _refuser("champ_ipn_duplique")

    headers = headers_api()
    cle = headers["API_KEY"]
    secret = headers["API_SECRET"]

    evenement = donnees.get("type_event")
    if not isinstance(evenement, str) or evenement not in ("sale_complete", "sale_canceled"):
        _refuser("evenement_ipn_non_pris_en_charge")
    reference = donnees.get("ref_command")
    if not isinstance(reference, str) or len(reference) != 36:
        _refuser("reference_ipn_invalide")
    try:
        identifiant = UUID(reference)
    except (ValueError, TypeError, AttributeError):
        _refuser("reference_ipn_invalide")
    if str(identifiant) != reference:
        _refuser("reference_ipn_invalide")

    montant, texte_signe = _montant_et_texte(donnees.get("item_price"))
    empreinte = donnees.get("hmac_compute")
    if not isinstance(empreinte, str) or not re.fullmatch(r"[a-fA-F0-9]{64}", empreinte):
        _refuser("hmac_ipn_absent_ou_invalide")
    message = f"{texte_signe}|{reference}|{cle}".encode("utf-8")
    attendu = hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(attendu, empreinte.lower()):
        _refuser("hmac_ipn_non_valide")

    token = donnees.get("token")
    if not token_valide(token):
        _refuser("token_ipn_invalide")
    devise = donnees.get("currency")
    if not isinstance(devise, str) or devise.upper() != "XOF":
        _refuser("devise_ipn_invalide")
    environnement = donnees.get("env")
    if not isinstance(environnement, str) or environnement != environnement_api():
        _refuser("environnement_ipn_incompatible")

    # CreditPro ne prend pas encore en charge les promotions du prestataire.
    if "promo_enabled" in donnees:
        valeur = donnees["promo_enabled"]
        desactive = (
            valeur is False or (type(valeur) is int and valeur == 0)
            or (isinstance(valeur, str) and valeur in ("0", "false", "False"))
        )
        if not desactive:
            _refuser("promotion_ipn_non_prise_en_charge")
    for champ in ("initial_item_price", "final_item_price"):
        if champ in donnees:
            valeur, _ = _montant_et_texte(donnees[champ])
            if valeur != montant:
                _refuser("montants_ipn_incoherents")

    return AnnoncePayTech(
        type_event=evenement,
        transaction_id=identifiant,
        montant=montant,
        devise="XOF",
        environnement="production" if environnement == "prod" else "test",
        token=token,
    )
