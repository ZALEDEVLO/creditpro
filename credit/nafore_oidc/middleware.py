import base64
import binascii
import json
import re
from urllib.parse import unquote_plus

from django.http import Http404, JsonResponse
from django.shortcuts import redirect
from django.db import transaction
from django.utils.cache import add_never_cache_headers
from django.core.exceptions import PermissionDenied

from .configuration import PREFIXE, configuration


def erreur(code, statut=400):
    return JsonResponse({"error": code}, status=statut)


def proprietaire_courant(user_id, identifiant):
    from credit.models import Proprietaire
    try:
        profil = Proprietaire.objects.select_related("utilisateur").get(
            pk=identifiant, utilisateur_id=user_id,
        )
    except (Proprietaire.DoesNotExist, ValueError, TypeError):
        return None
    user = profil.utilisateur
    if not profil.actif or not profil.email_est_verifie or not user.is_active or user.is_staff or user.is_superuser:
        return None
    return profil


class GardeNaforeOIDC:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.path_info.startswith(PREFIXE):
            return self.get_response(request)
        config = configuration()
        if config is None:
            return self.fermer(erreur("not_found", 404))
        if not request.is_secure():
            return self.fermer(erreur("https_required"))
        chemin = request.path_info[len(PREFIXE):].rstrip("/")
        permis = {"authorize", "token", "userinfo", ".well-known/openid-configuration", ".well-known/jwks.json"}
        if chemin not in permis:
            return self.fermer(erreur("not_found", 404))
        with transaction.atomic():
            try:
                reponse = self.controler(request, chemin, config)
            except Http404:
                reponse = erreur("not_found", 404)
            except PermissionDenied:
                reponse = erreur("access_denied", 403)
            if reponse is None:
                reponse = self.get_response(request)
            if chemin == ".well-known/openid-configuration" and reponse.status_code == 200:
                contenu = json.loads(reponse.content)
                for nom in ("registration_endpoint", "revocation_endpoint", "introspection_endpoint", "device_authorization_endpoint", "end_session_endpoint"):
                    contenu.pop(nom, None)
                contenu.update({
                    "response_types_supported": ["code"],
                    "grant_types_supported": ["authorization_code"],
                    "scopes_supported": ["openid"],
                    "token_endpoint_auth_methods_supported": ["client_secret_basic"],
                    "code_challenge_methods_supported": ["S256"],
                })
                reponse = JsonResponse(contenu)
        return self.fermer(reponse)

    @staticmethod
    def fermer(reponse):
        add_never_cache_headers(reponse)
        reponse["X-Robots-Tag"] = "noindex, nofollow"
        return reponse

    def controler(self, request, chemin, config):
        owner, client_id, callback = config
        if chemin.startswith(".well-known/"):
            return None if request.method == "GET" else erreur("invalid_request", 405)
        if chemin == "authorize":
            if request.method not in ("GET", "POST"):
                return erreur("invalid_request", 405)
            if not request.user.is_authenticated:
                return redirect("credit:connexion")
            from credit.views import _proprietaire_de_la_requete
            profil = _proprietaire_de_la_requete(request)
            if profil.pk != owner:
                raise Http404
            donnees = request.GET if request.method == "GET" else request.POST
            permis = {"client_id", "redirect_uri", "response_type", "scope", "state", "nonce", "code_challenge", "code_challenge_method", "allow", "csrfmiddlewaretoken", "claims", "resource"}
            if any(k not in permis or len(donnees.getlist(k)) != 1 for k in donnees):
                return erreur("invalid_request")
            if donnees.get("resource", "") != "" or donnees.get("claims", "") not in ("", "null"):
                return erreur("invalid_request")
            if donnees.get("client_id") != client_id or donnees.get("redirect_uri") != callback:
                return erreur("invalid_request")
            if donnees.get("response_type") != "code" or donnees.get("scope") != "openid":
                return erreur("invalid_request")
            if donnees.get("code_challenge_method") != "S256" or not re.fullmatch(r"[A-Za-z0-9_-]{43}", donnees.get("code_challenge", "")):
                return erreur("invalid_request")
            if any(not 32 <= len(donnees.get(nom, "")) <= 512 for nom in ("state", "nonce")):
                return erreur("invalid_request")
            from oauth2_provider.models import get_application_model
            application = get_application_model().objects.filter(client_id=client_id).first()
            if application is None or application.redirect_uris != callback or application.client_type != "confidential" or application.authorization_grant_type != "authorization-code" or application.algorithm != "RS256":
                return erreur("invalid_client", 403)
            return None
        if chemin == "token":
            if request.method != "POST":
                return erreur("invalid_request", 405)
            if request.GET:
                return erreur("invalid_request")
            if request.POST.get("grant_type") != "authorization_code":
                return erreur("unsupported_grant_type")
            permis = {"grant_type", "code", "redirect_uri", "code_verifier"}
            if any(k not in permis or len(request.POST.getlist(k)) != 1 for k in request.POST):
                return erreur("invalid_request")
            if request.POST.get("redirect_uri") != callback:
                return erreur("invalid_grant")
            if not re.fullmatch(r"[A-Za-z0-9._~-]{43,128}", request.POST.get("code_verifier", "")):
                return erreur("invalid_grant")
            entete = request.META.get("HTTP_AUTHORIZATION", "")
            methode, _, valeur = entete.partition(" ")
            try:
                identifiant = unquote_plus(base64.b64decode(valeur, validate=True).decode("utf-8").split(":", 1)[0])
            except (binascii.Error, UnicodeError, ValueError):
                identifiant = None
            if methode.lower() != "basic" or identifiant != client_id:
                return erreur("invalid_client", 401)
            from oauth2_provider.models import get_grant_model
            code = request.POST.get("code", "")
            if not code or len(code) > 1024:
                return erreur("invalid_grant")
            grant = get_grant_model().objects.select_related("application").filter(code=code, application__client_id=client_id).first()
            if grant is None or grant.is_expired() or grant.application.algorithm != "RS256":
                return erreur("invalid_grant")
            if proprietaire_courant(grant.user_id, owner) is None:
                return erreur("invalid_grant")
            return None
        if chemin == "userinfo":
            if request.method != "GET":
                return erreur("invalid_request", 405)
            if request.GET or not request.META.get("HTTP_AUTHORIZATION", "").lower().startswith("bearer "):
                return erreur("invalid_token", 401)
            from oauth2_provider.views.mixins import OAuthLibMixin
            valide, oauth_request = OAuthLibMixin().verify_request(request)
            if not valide:
                return erreur("invalid_token", 401)
            application = getattr(oauth_request, "client", None)
            utilisateur = getattr(oauth_request, "user", None)
            if getattr(application, "client_id", None) != client_id or proprietaire_courant(getattr(utilisateur, "pk", None), owner) is None:
                return erreur("invalid_token", 401)
            return None
        return erreur("not_found", 404)
