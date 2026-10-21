"""Client PayDunya test/live, sans ecriture en base ni attribution.

Les appels reseau doivent avoir lieu hors des transactions de base.
L'appelant doit persister la tentative avant la creation, puis son
resultat, y compris un token recupere lors d'une reponse inattendue.
Aucune relance automatique de creation n'est effectuee.
"""

import re
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.core.validators import validate_email
from django.db import connection
from .paydunya_configuration import mode_configure, exiger_paiement_active, exiger_sandbox
from .paydunya_protocol import API_BASES, token_valide, liens_facture


API_SANDBOX = "https://app.paydunya.com/sandbox-api/v1"
DOMAINES = ("paydunya.com", "app.paydunya.com")
STATUTS = {"pending", "completed", "cancelled", "failed"}


class ErreurPayDunya(Exception):
    """Erreur filtree ; ne contient pas le corps brut du prestataire."""

    def __init__(self, code, *, creation_incertaine=False,
                 http_prestataire=None, code_prestataire=None,
                 token_recupere=None):
        super().__init__(code)
        self.code = code
        self.creation_incertaine = creation_incertaine
        self.http_prestataire = http_prestataire
        self.code_prestataire = code_prestataire
        # Pour rapprochement interne seulement : ne pas journaliser.
        self.token_recupere = token_recupere


def _token_valide(token):
    return token_valide(token, mode_configure())


def _montant_entier(valeur, *, strictement_positif=True):
    if isinstance(valeur, bool) or not isinstance(valeur, (str, int, float, Decimal)):
        raise ValidationError("Montant invalide.")
    try:
        montant = Decimal(str(valeur))
    except (InvalidOperation, ValueError):
        raise ValidationError("Montant invalide.") from None
    minimum = Decimal("1") if strictement_positif else Decimal("0")
    if (
        not montant.is_finite()
        or montant < minimum
        or montant > Decimal("99999999999999")
        or montant != montant.to_integral_value()
    ):
        raise ValidationError("Le montant doit etre un entier FCFA valide.")
    return montant


def _configuration():
    if not getattr(settings, "PAYDUNYA_ENABLED", False):
        raise ImproperlyConfigured("L'integration PayDunya est desactivee.")
    mode = exiger_paiement_active()
    if mode == "test" and getattr(settings, "PAYDUNYA_SANDBOX_API_BASE_URL", API_SANDBOX) != API_SANDBOX:
        raise ImproperlyConfigured("L'endpoint sandbox configure est inattendu.")
    if connection.in_atomic_block or not connection.get_autocommit():
        raise ImproperlyConfigured(
            "Les appels PayDunya doivent etre effectues hors transaction de base."
        )
    noms = {
        "PAYDUNYA-MASTER-KEY": "PAYDUNYA_MASTER_KEY",
        "PAYDUNYA-PRIVATE-KEY": "PAYDUNYA_PRIVATE_KEY",
        "PAYDUNYA-TOKEN": "PAYDUNYA_TOKEN",
    }
    headers = {"Content-Type": "application/json",
               "Accept": "application/json"}
    for entete, nom in noms.items():
        valeur = getattr(settings, nom, "")
        if not isinstance(valeur, str):
            raise ImproperlyConfigured("Identifiants PayDunya invalides.")
        valeur = valeur.strip()
        if (
            not valeur or valeur.upper().startswith("REMPLACER")
            or set(valeur) == {"*"}
            or not valeur.isascii()
            or any(not c.isprintable() for c in valeur)
        ):
            raise ImproperlyConfigured(
                "Identifiants PayDunya incomplets ou invalides.")
        if mode == "live" and nom == "PAYDUNYA_PRIVATE_KEY" and valeur.startswith("test_"):
            raise ImproperlyConfigured("Une cle privee sandbox ne peut pas etre utilisee en live.")
        headers[entete] = valeur
    return headers


def _origine_https(valeur):
    if (
        not isinstance(valeur, str) or not valeur
        or valeur != valeur.strip() or len(valeur) > 2048
        or any(not c.isprintable() for c in valeur)
        or "\\" in valeur
    ):
        raise ValidationError("URL HTTPS invalide.")
    try:
        parties = urlsplit(valeur)
        port = parties.port
        domaine = parties.hostname
    except ValueError:
        raise ValidationError("URL HTTPS invalide.") from None
    if (
        parties.scheme != "https" or not domaine
        or parties.username is not None or parties.password is not None
        or port not in (None, 443) or parties.fragment
    ):
        raise ValidationError("URL HTTPS invalide.")
    return parties


def _verifier_actions(callback_url, return_url, cancel_url):
    origine = getattr(settings, "PAYDUNYA_PUBLIC_BASE_URL", "")
    try:
        base = _origine_https(origine)
        if base.path not in ("", "/") or base.query:
            raise ValidationError("Origine publique invalide.")
        for url in (callback_url, return_url, cancel_url):
            parties = _origine_https(url)
            if parties.netloc != base.netloc or not parties.path.startswith("/"):
                raise ValidationError(
                    "L'URL ne correspond pas a l'origine configuree.")
    except ValidationError:
        raise ImproperlyConfigured(
            "Configurer une origine publique HTTPS et des URL d'action coherentes."
        ) from None


def _appeler(method, chemin, *, payload=None, creation=False):
    headers = _configuration()
    try:
        with httpx.Client(
            timeout=httpx.Timeout(20.0, connect=10.0),
            follow_redirects=False, trust_env=False, verify=True,
        ) as client:
            response = client.request(
                method, API_BASES[mode_configure()] + chemin,
                headers=headers, json=payload,
            )
    except httpx.RequestError:
        raise ErreurPayDunya(
            "reseau_indisponible", creation_incertaine=creation,
        ) from None
    try:
        donnees = response.json()
    except ValueError:
        raise ErreurPayDunya(
            "json_invalide", creation_incertaine=creation,
            http_prestataire=response.status_code,
        ) from None
    if not isinstance(donnees, dict):
        raise ErreurPayDunya(
            "structure_invalide", creation_incertaine=creation,
            http_prestataire=response.status_code,
        )
    code = donnees.get("response_code")
    code = code if isinstance(code, str) and re.fullmatch(
        r"[0-9]{2,5}", code) else None
    if response.status_code != 200 or code != "00":
        token = donnees.get("token")
        raise ErreurPayDunya(
            "reponse_non_acceptee", creation_incertaine=creation,
            http_prestataire=response.status_code, code_prestataire=code,
            token_recupere=token if creation and _token_valide(
                token) else None,
        )
    return donnees


def creer_facture(*, transaction_id, montant, nom_offre,
                          nom_client, email_facturation,
                          callback_url, return_url, cancel_url):
    """Un appel cree une nouvelle facture : ne pas appeler deux fois.

    A utiliser seulement depuis le futur service d'orchestration,
    apres reservation persistante de la tentative locale.
    Les URL et conditions commerciales doivent venir du serveur.
    """
    try:
        identifiant = str(UUID(str(transaction_id)))
    except (ValueError, TypeError, AttributeError):
        raise ValidationError(
            "Reference locale de transaction invalide.") from None
    montant = _montant_entier(montant)
    if not isinstance(nom_offre, str) or not nom_offre.strip() or len(nom_offre) > 100:
        raise ValidationError("Nom d'offre invalide.")
    if not isinstance(nom_client, str) or not nom_client.strip() or len(nom_client) > 150:
        raise ValidationError("Nom de facturation invalide.")
    if not isinstance(email_facturation, str) or len(email_facturation) > 254:
        raise ValidationError("Adresse de facturation invalide.")
    email_facturation = email_facturation.strip()
    validate_email(email_facturation)
    _verifier_actions(callback_url, return_url, cancel_url)
    boutique = getattr(settings, "PAYDUNYA_STORE_NAME", "")
    if not isinstance(boutique, str) or not boutique.strip():
        raise ImproperlyConfigured("Le nom de boutique est vide.")
    payload = {
        "invoice": {
            "total_amount": int(montant),
            "description": f"Abonnement CreditPro{' TEST' if mode_configure() == 'test' else ''} - {nom_offre.strip()}",
            "customer": {"name": nom_client.strip(), "email": email_facturation},
        },
        "store": {"name": boutique.strip()},
        "custom_data": {"transaction_abonnement_id": identifiant},
        "actions": {
            "callback_url": callback_url, "return_url": return_url,
            "cancel_url": cancel_url,
        },
    }
    donnees = _appeler("POST", "/checkout-invoice/create",
                       payload=payload, creation=True)
    token = donnees.get("token")
    if not _token_valide(token):
        raise ErreurPayDunya(
            "token_creation_inattendu", creation_incertaine=True,
            http_prestataire=200, code_prestataire="00",
        )
    liens = liens_facture(token, mode_configure())
    url = donnees.get("response_text")
    if not isinstance(url, str) or url not in liens:
        raise ErreurPayDunya(
            "lien_creation_inattendu", creation_incertaine=True,
            http_prestataire=200, code_prestataire="00", token_recupere=token,
        )
    return {"token": token, "url_paiement": url, "response_code": "00"}


def consulter_facture(*, token):
    """Retourne seulement les champs utiles a la verification metier.

    Un statut completed n'attribue pas a lui seul un abonnement :
    le futur traitement devra comparer montant et reference locale.
    """
    if not _token_valide(token):
        raise ValidationError("Token sandbox invalide.")
    donnees = _appeler("GET", f"/checkout-invoice/confirm/{token}")
    facture = donnees.get("invoice")
    if donnees.get("mode") != mode_configure():
        raise ErreurPayDunya("mode_inattendu")
    if not isinstance(facture, dict) or facture.get("token") != token:
        raise ErreurPayDunya("facture_non_correspondante")
    statut = donnees.get("status")
    if not isinstance(statut, str) or statut not in STATUTS:
        raise ErreurPayDunya("statut_inattendu")
    try:
        montant = _montant_entier(facture.get(
            "total_amount"), strictement_positif=False)
    except ValidationError:
        raise ErreurPayDunya("montant_prestataire_invalide") from None
    custom = donnees.get("custom_data")
    identifiant = custom.get("transaction_abonnement_id") if isinstance(
        custom, dict) else None
    try:
        identifiant = str(UUID(str(identifiant)))
    except (ValueError, TypeError, AttributeError):
        raise ErreurPayDunya("reference_locale_absente_ou_invalide") from None
    recu = donnees.get("receipt_url")
    recus_acceptes = liens_facture(token, mode_configure(), recu=True)
    url_recu = recu if isinstance(recu, str) and recu in recus_acceptes else ""
    return {
        "token": token, "mode": mode_configure(), "statut": statut,
        "montant": montant, "transaction_id": identifiant,
        "url_recu": url_recu, "response_code": "00",
    }


def creer_facture_sandbox(**kwargs):
    exiger_sandbox()
    return creer_facture(**kwargs)


def consulter_facture_sandbox(**kwargs):
    exiger_sandbox()
    return consulter_facture(**kwargs)
