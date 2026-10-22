"""Vues propriétaire : actions POST protégées, consultation GET sans écriture."""

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import NoReverseMatch, reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_GET, require_POST

from .abonnement_acces_services import ecriture_metier_autorisee
from .abonnement_attribution_services import attribuer_periode_transaction as attribuer_periode_transaction_test
from .models import (
    MoyenPaiementAbonnement,
    StatutTransactionAbonnement,
    TransactionAbonnement,
)
from .paydunya_services import (
    DOMAINES,
    ErreurPayDunya,
    _token_valide,
    _verifier_actions,
)
from .paydunya_lancement_services import (
    lancer_paiement_abonnement as lancer_paiement_abonnement_test,
    _lien_local_valide,
)
from .paydunya_verification_services import verifier_paiement_abonnement as verifier_paiement_abonnement_test
from .paydunya_configuration import paiement_active, attribution_active, mode_configure, environnement_configure
from .paydunya_protocol import liens_facture
from .transaction_abonnement_services import (
    preparer_transaction_abonnement,
    choisir_moyen_paiement_abonnement,
)
from .views import _proprietaire_de_la_requete
from .abonnement_reprise_services import reprendre_transaction_abonnement
from .abonnement_reprise_affichage import contexte_reprise


def _paiement_active():
    return paiement_active()


def _urls_actions(pk):
    base = getattr(settings, "PAYDUNYA_PUBLIC_BASE_URL", "").rstrip("/")
    try:
        urls = {
            "callback_url": base + reverse("proprietaire_abonnement:paydunya_ipn"),
            "return_url": base + reverse(
                "proprietaire_abonnement:transaction_retour",
                kwargs={"pk": pk},
            ),
            "cancel_url": base + reverse(
                "proprietaire_abonnement:transaction_annulation",
                kwargs={"pk": pk},
            ),
        }
    except NoReverseMatch:
        raise ImproperlyConfigured(
            "La route IPN PayDunya n'est pas configuree."
        ) from None
    _verifier_actions(**urls)
    return urls


def _transaction_du_proprietaire(proprietaire, pk):
    return get_object_or_404(
        TransactionAbonnement.objects.select_related("abonnement", "offre", "commande"),
        pk=pk,
        proprietaire=proprietaire,
    )


def _url_recu_affichable(paiement):
    """Contrôle local du reçu : aucun réseau ni écriture en base."""
    if paiement is None:
        return ""
    if (
        paiement.environnement != environnement_configure()
        or paiement.statut != StatutTransactionAbonnement.PAYEE
        or paiement.paiement_confirme_le is None
        or paiement.derniere_verification_reussie_le is None
        or paiement.statut_prestataire != "completed"
        or paiement.dernier_code_prestataire != "00"
        or paiement.devise != "XOF"
        or paiement.montant_verifie != paiement.montant
        or paiement.a_verifier
        or paiement.creation_resultat_incertain
    ):
        return ""
    token = paiement.reference_prestataire
    if not _token_valide(token):
        return ""
    recu = paiement.url_recu
    if not isinstance(recu, str):
        return ""
    urls_autorisees = liens_facture(token, mode_configure(), recu=True)
    return recu if recu in urls_autorisees else ""


def _contexte_transaction(proprietaire, *, paiement=None, erreurs=None):
    active = _paiement_active()
    reprise = contexte_reprise(paiement)
    preparable = bool(
        active
        and paiement
        and paiement.environnement == environnement_configure()
        and paiement.statut == StatutTransactionAbonnement.PREPAREE
        and not paiement.a_verifier
        and not paiement.creation_resultat_incertain
        and paiement.reference_prestataire is None
        and reprise["tentative_courante"]
        and not reprise["commande_payee"]
    )
    lancement = False
    if preparable:
        try:
            _urls_actions(paiement.pk)
            lancement = True
        except (ImproperlyConfigured, ValidationError):
            pass
    return {
        **reprise,
        "reprise_disponible": active and reprise["reprise_disponible"],
        "proprietaire": proprietaire,
        "paiement": paiement,
        "erreurs": erreurs or [],
        "mode_test": mode_configure() == "test",
        "moyens_paiement": MoyenPaiementAbonnement.choices,
        "url_recu_affichable": _url_recu_affichable(paiement),
        "moyen_modifiable": preparable,
        "lancement_disponible": lancement,
        "paiement_disponible": active,
        "verification_disponible": bool(
            active
            and paiement
            and paiement.environnement == environnement_configure()
            and paiement.reference_prestataire
        ),
        "lien_paiement_disponible": bool(
            active
            and paiement
            and paiement.environnement == environnement_configure()
            and paiement.statut == StatutTransactionAbonnement.EN_ATTENTE
            and not paiement.a_verifier
            and not paiement.creation_resultat_incertain
            and _lien_local_valide(paiement)
            and reprise["tentative_courante"]
            and not reprise["commande_payee"]
        ),
        # Droits métier : distincts des conditions de renouvellement.
        "ecritures_autorisees": ecriture_metier_autorisee(proprietaire),
    }


def _afficher(request, proprietaire, *, paiement=None, erreurs=None, status=200):
    response = render(
        request,
        ("credit/proprietaire/abonnement_transaction_live.html" if mode_configure() == "live"
         else "credit/proprietaire/abonnement_transaction.html"),
        _contexte_transaction(
            proprietaire,
            paiement=paiement,
            erreurs=erreurs,
        ),
        status=status,
    )
    response["Referrer-Policy"] = "same-origin"
    return response


def _indisponible(request, proprietaire, paiement=None):
    return _afficher(
        request,
        proprietaire,
        paiement=paiement,
        status=503,
        erreurs=[
            ("Le paiement sandbox est desactive ou sa configuration est incomplete." if mode_configure() == "test"
             else "Le paiement est temporairement indisponible.")
        ],
    )


@never_cache
@login_required(login_url="credit:connexion")
@require_POST
@csrf_protect
def proprietaire_transaction_preparer(request):
    proprietaire = _proprietaire_de_la_requete(request)
    if not _paiement_active():
        return _indisponible(request, proprietaire)
    codes = request.POST.getlist("offre_code")
    if len(codes) != 1 or not codes[0].strip():
        return _afficher(
            request,
            proprietaire,
            status=400,
            erreurs=["Selectionnez une offre valide."],
        )
    try:
        paiement, _ = preparer_transaction_abonnement(
            proprietaire_id=proprietaire.pk,
            offre_code=codes[0],
            environnement=environnement_configure(),
        )
    except ValidationError as exc:
        return _afficher(
            request, proprietaire, erreurs=exc.messages, status=400
        )
    except ImproperlyConfigured:
        return _indisponible(request, proprietaire)
    return redirect(
        "proprietaire_abonnement:transaction_detail", pk=paiement.pk
    )


@never_cache
@login_required(login_url="credit:connexion")
@require_GET
def proprietaire_transaction_detail(request, pk):
    proprietaire = _proprietaire_de_la_requete(request)
    paiement = _transaction_du_proprietaire(proprietaire, pk)
    return _afficher(request, proprietaire, paiement=paiement)


@never_cache
@login_required(login_url="credit:connexion")
@require_POST
@csrf_protect
def proprietaire_transaction_choisir_moyen(request, pk):
    proprietaire = _proprietaire_de_la_requete(request)
    paiement = _transaction_du_proprietaire(proprietaire, pk)
    if not _paiement_active():
        return _indisponible(request, proprietaire, paiement)
    valeurs = request.POST.getlist("moyen_paiement")
    if len(valeurs) != 1:
        return _afficher(
            request,
            proprietaire,
            paiement=paiement,
            status=400,
            erreurs=["Choix du moyen invalide."],
        )
    try:
        choisir_moyen_paiement_abonnement(
            proprietaire_id=proprietaire.pk,
            transaction_id=paiement.pk,
            moyen_paiement=valeurs[0],
        )
    except ValidationError as exc:
        paiement.refresh_from_db()
        return _afficher(
            request,
            proprietaire,
            paiement=paiement,
            erreurs=exc.messages,
            status=400,
        )
    except ImproperlyConfigured:
        return _indisponible(request, proprietaire, paiement)
    return redirect(
        "proprietaire_abonnement:transaction_detail", pk=paiement.pk
    )


@transaction.non_atomic_requests
@never_cache
@login_required(login_url="credit:connexion")
@require_POST
@csrf_protect
def proprietaire_transaction_lancer_paiement(request, pk):
    proprietaire = _proprietaire_de_la_requete(request)
    paiement = _transaction_du_proprietaire(proprietaire, pk)
    if not _paiement_active():
        return _indisponible(request, proprietaire, paiement)
    try:
        urls = _urls_actions(paiement.pk)
        paiement, _ = lancer_paiement_abonnement_test(
            proprietaire_id=proprietaire.pk,
            transaction_id=paiement.pk,
            **urls,
        )
    except ImproperlyConfigured:
        return _indisponible(request, proprietaire, paiement)
    except ValidationError as exc:
        paiement.refresh_from_db()
        return _afficher(
            request,
            proprietaire,
            paiement=paiement,
            erreurs=exc.messages,
            status=400,
        )
    except ErreurPayDunya:
        paiement.refresh_from_db()
        return _afficher(
            request,
            proprietaire,
            paiement=paiement,
            status=502,
            erreurs=[
                "Le resultat de cette tentative doit etre verifie. Consultez les options de reprise ci-dessous ; ne relancez pas la creation sur cette meme tentative."
            ],
        )
    if (
        paiement.statut != StatutTransactionAbonnement.EN_ATTENTE
        or not _lien_local_valide(paiement)
    ):
        return redirect(
            "proprietaire_abonnement:transaction_detail", pk=paiement.pk
        )
    response = redirect(paiement.url_paiement)
    response["Referrer-Policy"] = "no-referrer"
    return response


@transaction.non_atomic_requests
@never_cache
@login_required(login_url="credit:connexion")
@require_POST
@csrf_protect
def proprietaire_transaction_verifier(request, pk):
    proprietaire = _proprietaire_de_la_requete(request)
    paiement = _transaction_du_proprietaire(proprietaire, pk)
    if not _paiement_active():
        return _indisponible(request, proprietaire, paiement)
    try:
        paiement, _ = verifier_paiement_abonnement_test(
            proprietaire_id=proprietaire.pk,
            transaction_id=paiement.pk,
        )
    except ImproperlyConfigured:
        return _indisponible(request, proprietaire, paiement)
    except ValidationError as exc:
        paiement.refresh_from_db()
        return _afficher(
            request,
            proprietaire,
            paiement=paiement,
            erreurs=exc.messages,
            status=400,
        )
    except ErreurPayDunya:
        paiement.refresh_from_db()
        return _afficher(
            request,
            proprietaire,
            paiement=paiement,
            status=502,
            erreurs=[
                "La verification n'a pas abouti ou une incoherence doit etre examinee."
            ],
        )
    if paiement.statut == StatutTransactionAbonnement.PAYEE:
        if attribution_active():
            try:
                attribuer_periode_transaction_test(
                    proprietaire_id=proprietaire.pk,
                    transaction_id=paiement.pk,
                )
            except (ValidationError, ImproperlyConfigured):
                messages.warning(
                    request,
                    "Paiement confirme, mais attribution non effectuee ou a verifier.",
                )
            else:
                messages.success(
                    request,
                    ("Paiement sandbox confirme et periode attribuee." if mode_configure() == "test"
                     else "Paiement confirme et periode attribuee."),
                )
        else:
            messages.info(
                request,
                ("Paiement confirme. L'attribution de test est desactivee." if mode_configure() == "test"
                 else "Paiement confirme. L'attribution est temporairement desactivee."),
            )
    else:
        messages.info(
            request, "Statut consulte : " + paiement.get_statut_display()
        )
    return redirect(
        "proprietaire_abonnement:transaction_detail", pk=paiement.pk
    )


@never_cache
@login_required(login_url="credit:connexion")
@require_GET
def proprietaire_transaction_retour(request, pk):
    # Le retour navigateur ne confirme pas le paiement et ne lance aucun réseau.
    proprietaire = _proprietaire_de_la_requete(request)
    paiement = _transaction_du_proprietaire(proprietaire, pk)
    return _afficher(
        request,
        proprietaire,
        paiement=paiement,
        erreurs=[
            "Retour du prestataire : utilisez la verification pour actualiser le statut."
        ],
    )


@never_cache
@login_required(login_url="credit:connexion")
@require_GET
def proprietaire_transaction_annulation(request, pk):
    # Une URL d'annulation ne prouve pas le statut distant.
    proprietaire = _proprietaire_de_la_requete(request)
    paiement = _transaction_du_proprietaire(proprietaire, pk)
    return _afficher(
        request,
        proprietaire,
        paiement=paiement,
        erreurs=[
            "Parcours interrompu : le statut du paiement n'a pas ete modifie par ce retour."
        ],
    )


@never_cache
@login_required(login_url="credit:connexion")
@require_GET
def proprietaire_abonnement_offres_live(request):
    if mode_configure() == "test":
        from .proprietaire_abonnement_views import proprietaire_abonnement_offres
        return proprietaire_abonnement_offres(request)
    from .models import OffreAbonnement, TypeOffreAbonnement
    proprietaire = _proprietaire_de_la_requete(request)
    offres = OffreAbonnement.objects.filter(
        active=True,
        type_offre__in=[TypeOffreAbonnement.MENSUELLE, TypeOffreAbonnement.ANNUELLE],
    ).order_by("prix", "pk")
    return render(request, "credit/proprietaire/abonnement_offres_paiement.html", {
        "proprietaire": proprietaire,
        "offres": offres,
        "paiement_disponible": _paiement_active(),
        "mode_test": mode_configure() == "test",
    })


@never_cache
@login_required(login_url="credit:connexion")
@require_POST
@csrf_protect
def proprietaire_transaction_reessayer(request, pk):
    proprietaire = _proprietaire_de_la_requete(request)
    paiement = _transaction_du_proprietaire(proprietaire, pk)
    if not _paiement_active():
        return _indisponible(request, proprietaire, paiement)
    acceptations = request.POST.getlist("accepter_risque")
    if len(acceptations) > 1 or (acceptations and acceptations[0] != "oui"):
        return _afficher(request, proprietaire, paiement=paiement, status=400,
                         erreurs=["L'acceptation du risque est invalide."])
    try:
        suivante, creee = reprendre_transaction_abonnement(
            proprietaire_id=proprietaire.pk, transaction_id=paiement.pk,
            risque_accepte=acceptations == ["oui"],
        )
    except ValidationError as exc:
        paiement.refresh_from_db()
        return _afficher(request, proprietaire, paiement=paiement,
                         erreurs=exc.messages, status=400)
    except ImproperlyConfigured:
        return _indisponible(request, proprietaire, paiement)
    if creee:
        messages.info(request, "Nouvelle tentative preparee. Aucun nouveau paiement n'a encore ete effectue.")
    else:
        messages.info(request, "Une tentative existe deja : poursuivez depuis cette page.")
    return redirect("proprietaire_abonnement:transaction_detail", pk=suivante.pk)
