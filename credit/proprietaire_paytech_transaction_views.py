"""Parcours proprietaire PayTech de production, derriere un commutateur.

GET en lecture seule. Toute mutation passe par POST, login et CSRF.
Les anciennes transactions restent consultables sans action de paiement.
"""
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_GET, require_POST

from .models import OffreAbonnement, TransactionAbonnement, MoyenPaiementAbonnement
from .views import _proprietaire_de_la_requete
from .paytech_configuration import environnement_api, headers_api, verifier_urls
from .paytech_services import ErreurPayTech
from .paytech_lancement_services import lancer_paiement_abonnement_paytech
from .paytech_verification_services import verifier_paiement_abonnement_paytech
from .paytech_attribution_production_services import attribuer_periode_transaction_paytech
from .paytech_reprise_services import lien_local_valide
from .abonnement_reprise_affichage import contexte_reprise
from .abonnement_reprise_services import reprendre_transaction_abonnement
from .transaction_abonnement_services import preparer_transaction_abonnement, choisir_moyen_paiement_abonnement


def _service_actif():
    try:
        if (
            getattr(settings, "PAYTECH_OWNER_FLOW_ENABLED", False) is not True
            or settings.DEBUG is not False or environnement_api() != "prod"
        ):
            return False
        headers_api()
        return True
    except ImproperlyConfigured:
        return False


def _creation_active():
    return _service_actif() and all(getattr(settings, nom, False) is True for nom in (
        "PAYTECH_IPN_ENABLED", "PAYTECH_TRAITEMENT_ENABLED", "PAYTECH_ATTRIBUTION_ENABLED",
    ))


def _urls_actions(pk):
    origine = getattr(settings, "PAYTECH_PUBLIC_BASE_URL", "")
    if not isinstance(origine, str):
        raise ImproperlyConfigured("Origine publique PayTech invalide.")
    origine = origine.rstrip("/")
    urls = {
        "ipn_url": origine + reverse("proprietaire_abonnement:paytech_ipn"),
        "success_url": origine + reverse("proprietaire_abonnement:transaction_retour", kwargs={"pk": pk}),
        "cancel_url": origine + reverse("proprietaire_abonnement:transaction_annulation", kwargs={"pk": pk}),
    }
    verifier_urls(**urls)
    return urls


def _paiement(proprietaire, pk, *, operation=False):
    requete = TransactionAbonnement.objects.select_related("offre", "abonnement", "commande").filter(proprietaire=proprietaire)
    if operation:
        requete = requete.filter(prestataire="paytech", environnement="production")
    return get_object_or_404(requete, pk=pk)


def _contexte(proprietaire, paiement=None, erreurs=None, notice=""):
    historique = bool(paiement and (paiement.prestataire != "paytech" or paiement.environnement != "production"))
    reprise = contexte_reprise(None if historique else paiement, prestataire="paytech")
    # Un historique incoherent ne doit pas exposer les objets d'un autre espace.
    reprise["tentatives_commande"] = [
        t for t in reprise.get("tentatives_commande", []) if t.proprietaire_id == proprietaire.pk
    ]
    if reprise.get("tentative_recente") is not None and reprise["tentative_recente"].proprietaire_id != proprietaire.pk:
        reprise["tentative_recente"] = None
    creation = _creation_active()
    if creation and paiement is not None and not historique:
        try:
            _urls_actions(paiement.pk)
        except ImproperlyConfigured:
            creation = False
    eligible = bool(paiement and not historique and not paiement.a_verifier and not paiement.creation_resultat_incertain)
    return {
        **reprise, "proprietaire": proprietaire, "paiement": paiement,
        "historique": historique, "erreurs": erreurs or [], "notice": notice,
        "moyens_paiement": MoyenPaiementAbonnement.choices,
        "paiement_disponible": creation,
        "moyen_modifiable": bool(creation and eligible and reprise["lancement_autorise"]),
        "lancement_disponible": bool(creation and eligible and reprise["lancement_autorise"]),
        "lien_paiement_disponible": bool(
            creation and eligible and paiement.statut == "en_attente"
            and lien_local_valide(paiement) and reprise["tentative_courante"]
            and not reprise["reprise_bloquante"] and not reprise["commande_payee"]
        ),
        "verification_disponible": bool(_service_actif() and paiement and not historique and paiement.reference_prestataire),
        "reprise_disponible": bool(creation and not historique and reprise["reprise_disponible"]),
    }


def _afficher(request, proprietaire, paiement=None, *, erreurs=None, notice="", status=200):
    reponse = render(request, "credit/proprietaire/paytech_transaction.html", _contexte(proprietaire, paiement, erreurs, notice), status=status)
    reponse["Referrer-Policy"] = "no-referrer"
    return reponse


def _indisponible(request, proprietaire, paiement=None):
    return _afficher(request, proprietaire, paiement, erreurs=["Le paiement est temporairement indisponible."], status=503)


def _retour_detail(pk):
    reponse = redirect("proprietaire_abonnement:transaction_detail", pk=pk)
    reponse["Referrer-Policy"] = "no-referrer"
    return reponse


@never_cache
@login_required(login_url="credit:connexion")
@require_GET
def proprietaire_abonnement_offres_live(request):
    proprietaire = _proprietaire_de_la_requete(request)
    active = _creation_active()
    offres = OffreAbonnement.objects.filter(active=True, type_offre__in=("mensuelle", "annuelle")).order_by("prix", "pk")
    reponse = render(request, "credit/proprietaire/paytech_offres.html", {
        "proprietaire": proprietaire, "offres": offres, "paiement_disponible": active,
    }, status=200 if active else 503)
    reponse["Referrer-Policy"] = "no-referrer"
    return reponse


@never_cache
@login_required(login_url="credit:connexion")
@require_POST
@csrf_protect
def proprietaire_transaction_preparer(request):
    proprietaire = _proprietaire_de_la_requete(request)
    if not _creation_active():
        return _indisponible(request, proprietaire)
    codes = request.POST.getlist("offre_code")
    if len(codes) != 1 or not codes[0].strip():
        return _afficher(request, proprietaire, erreurs=["Selectionnez une seule offre valide."], status=400)
    try:
        paiement, _ = preparer_transaction_abonnement(
            proprietaire_id=proprietaire.pk, offre_code=codes[0],
            prestataire="paytech", environnement="production",
        )
    except ValidationError as erreur:
        return _afficher(request, proprietaire, erreurs=erreur.messages, status=400)
    except ImproperlyConfigured:
        return _indisponible(request, proprietaire)
    return _retour_detail(paiement.pk)


@never_cache
@login_required(login_url="credit:connexion")
@require_GET
def proprietaire_transaction_detail(request, pk):
    proprietaire = _proprietaire_de_la_requete(request)
    return _afficher(request, proprietaire, _paiement(proprietaire, pk))


@never_cache
@login_required(login_url="credit:connexion")
@require_POST
@csrf_protect
def proprietaire_transaction_choisir_moyen(request, pk):
    proprietaire = _proprietaire_de_la_requete(request)
    paiement = _paiement(proprietaire, pk, operation=True)
    if not _creation_active():
        return _indisponible(request, proprietaire, paiement)
    valeurs = request.POST.getlist("moyen_paiement")
    if len(valeurs) != 1:
        return _afficher(request, proprietaire, paiement, erreurs=["Choix du moyen invalide."], status=400)
    try:
        choisir_moyen_paiement_abonnement(
            proprietaire_id=proprietaire.pk, transaction_id=paiement.pk,
            moyen_paiement=valeurs[0], prestataire="paytech",
        )
    except ValidationError as erreur:
        paiement.refresh_from_db()
        return _afficher(request, proprietaire, paiement, erreurs=erreur.messages, status=400)
    except ImproperlyConfigured:
        return _indisponible(request, proprietaire, paiement)
    return _retour_detail(paiement.pk)


@transaction.non_atomic_requests
@never_cache
@login_required(login_url="credit:connexion")
@require_POST
@csrf_protect
def proprietaire_transaction_lancer_paiement(request, pk):
    proprietaire = _proprietaire_de_la_requete(request)
    paiement = _paiement(proprietaire, pk, operation=True)
    if not _creation_active():
        return _indisponible(request, proprietaire, paiement)
    contexte = _contexte(proprietaire, paiement)
    if not (contexte["lancement_disponible"] or contexte["lien_paiement_disponible"]):
        return _afficher(request, proprietaire, paiement, erreurs=["Cette tentative ne peut pas etre lancee. Verifiez son historique."], status=400)
    try:
        paiement, _ = lancer_paiement_abonnement_paytech(
            proprietaire_id=proprietaire.pk, transaction_id=paiement.pk,
            **_urls_actions(paiement.pk),
        )
    except ImproperlyConfigured:
        return _indisponible(request, proprietaire, paiement)
    except ValidationError as erreur:
        paiement.refresh_from_db()
        return _afficher(request, proprietaire, paiement, erreurs=erreur.messages, status=400)
    except ErreurPayTech:
        paiement.refresh_from_db()
        return _afficher(request, proprietaire, paiement, erreurs=["Le resultat doit etre verifie. Ne creez pas une autre facture et ne payez pas une seconde fois."], status=502)
    if paiement.statut != "en_attente" or not lien_local_valide(paiement):
        return _retour_detail(paiement.pk)
    reponse = redirect(paiement.url_paiement)
    reponse["Referrer-Policy"] = "no-referrer"
    return reponse


@transaction.non_atomic_requests
@never_cache
@login_required(login_url="credit:connexion")
@require_POST
@csrf_protect
def proprietaire_transaction_verifier(request, pk):
    proprietaire = _proprietaire_de_la_requete(request)
    paiement = _paiement(proprietaire, pk, operation=True)
    if not _service_actif():
        return _indisponible(request, proprietaire, paiement)
    if paiement.derniere_verification_le and (timezone.now() - paiement.derniere_verification_le).total_seconds() < 60:
        return _afficher(request, proprietaire, paiement, erreurs=["Attendez 60 secondes entre deux consultations."], status=429)
    try:
        paiement, _ = verifier_paiement_abonnement_paytech(proprietaire_id=proprietaire.pk, transaction_id=paiement.pk)
    except ImproperlyConfigured:
        return _indisponible(request, proprietaire, paiement)
    except ValidationError as erreur:
        return _afficher(request, proprietaire, paiement, erreurs=erreur.messages, status=400)
    except ErreurPayTech:
        paiement.refresh_from_db()
        return _afficher(request, proprietaire, paiement, erreurs=["La verification n'a pas abouti. Ne refaites pas le paiement."], status=502)
    if paiement.statut == "payee":
        if getattr(settings, "PAYTECH_ATTRIBUTION_ENABLED", False) is True:
            try:
                attribuer_periode_transaction_paytech(proprietaire_id=proprietaire.pk, transaction_id=paiement.pk)
            except (ValidationError, ImproperlyConfigured):
                messages.warning(request, "Paiement confirme ; attribution a examiner. Ne payez pas de nouveau.")
            else:
                messages.success(request, "Paiement confirme et periode attribuee.")
        else:
            messages.info(request, "Paiement confirme ; attribution temporairement suspendue.")
    else:
        messages.info(request, "Paiement encore en attente de confirmation.")
    return _retour_detail(paiement.pk)


@never_cache
@login_required(login_url="credit:connexion")
@require_GET
def proprietaire_transaction_retour(request, pk):
    proprietaire = _proprietaire_de_la_requete(request)
    return _afficher(request, proprietaire, _paiement(proprietaire, pk), notice="Retour du prestataire : ce retour ne confirme pas le paiement. Consultez le statut.")


@never_cache
@login_required(login_url="credit:connexion")
@require_GET
def proprietaire_transaction_annulation(request, pk):
    proprietaire = _proprietaire_de_la_requete(request)
    return _afficher(request, proprietaire, _paiement(proprietaire, pk), notice="Parcours interrompu : le statut financier n'a pas ete modifie par ce retour.")


@never_cache
@login_required(login_url="credit:connexion")
@require_POST
@csrf_protect
def proprietaire_transaction_reessayer(request, pk):
    proprietaire = _proprietaire_de_la_requete(request)
    paiement = _paiement(proprietaire, pk, operation=True)
    if not _creation_active():
        return _indisponible(request, proprietaire, paiement)
    valeurs = request.POST.getlist("accepter_risque")
    if len(valeurs) > 1 or (valeurs and valeurs[0] != "oui"):
        return _afficher(request, proprietaire, paiement, erreurs=["Acceptation du risque invalide."], status=400)
    try:
        suivante, _ = reprendre_transaction_abonnement(
            proprietaire_id=proprietaire.pk, transaction_id=paiement.pk,
            risque_accepte=valeurs == ["oui"], prestataire="paytech",
        )
    except ValidationError as erreur:
        return _afficher(request, proprietaire, paiement, erreurs=erreur.messages, status=400)
    except ImproperlyConfigured:
        return _indisponible(request, proprietaire, paiement)
    messages.info(request, "Tentative existante retrouvee. Aucun nouveau paiement n'a ete effectue.")
    return _retour_detail(suivante.pk)
