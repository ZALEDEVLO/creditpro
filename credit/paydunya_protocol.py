"""Regles de protocole pures : aucune dependance Django, aucun reseau."""
import re

API_BASES = {
    "test": "https://app.paydunya.com/sandbox-api/v1",
    "live": "https://app.paydunya.com/api/v1",
}
ENVIRONNEMENTS = {"test": "test", "live": "production"}
DOMAINES = ("paydunya.com", "app.paydunya.com")


def verifier_mode(mode):
    if mode not in API_BASES:
        raise ValueError("Mode PayDunya non reconnu.")
    return mode


def token_valide(token, mode):
    verifier_mode(mode)
    if not isinstance(token, str) or not 1 <= len(token) <= 255:
        return False
    if re.fullmatch(r"[A-Za-z0-9_-]+", token) is None:
        return False
    return token.startswith("test_") and len(token) > 5 if mode == "test" else not token.startswith("test_")


def liens_facture(token, mode, *, recu=False):
    if not token_valide(token, mode):
        return frozenset()
    prefixe = "sandbox-checkout" if mode == "test" else "checkout"
    chemin = f"receipt/pdf/{token}.pdf" if recu else f"invoice/{token}"
    return frozenset(f"https://{d}/{prefixe}/{chemin}" for d in DOMAINES)
