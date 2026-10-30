from datetime import timedelta

from django.conf import settings
from django.contrib.auth import login as auth_login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView, LogoutView
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Sum
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.http import (
    require_GET,
    require_http_methods,
    require_POST,
)

from .auth_forms import (
    ConnexionProprietaireForm,
    VerificationCodeEmailForm,
)
from .email_services import envoyer_code_email, verifier_code_email
from .inscription_forms import InscriptionProprietaireForm
from .inscription_services import creer_compte_proprietaire
from .models import (
    ZERO,
    Client,
    Dette,
    DetteFournisseur,
    Fournisseur,
    Paiement,
    Proprietaire,
    ReglementFournisseur,
    StatutPaiement,
    UsageCodeEmail,
)


CONTEXTE_VERIFICATION = "credit_verification_en_attente"
PREUVE_CONNEXION = "credit_connexion_verifiee"

# Durée du parcours, distincte de l'expiration du code dans le service.
DUREE_CONTEXTE = timedelta(minutes=15)


# ==================================================
# CONTEXTE DE VÉRIFICATION
# ==================================================
def _enregistrer_contexte(request, proprietaire, usage, backend):
    """Enregistre le parcours sans authentifier l'utilisateur."""

    request.session.cycle_key()
    request.session.pop(PREUVE_CONNEXION, None)

    contexte = {
        "proprietaire_id": proprietaire.pk,
        "utilisateur_id": str(proprietaire.utilisateur_id),
        "usage": usage,
        "backend": backend,
        "auth_hash": proprietaire.utilisateur.get_session_auth_hash(),
        "cree_timestamp": timezone.now().timestamp(),
        "demande_id": None,
        "erreur_envoi": "",
    }

    request.session[CONTEXTE_VERIFICATION] = contexte
    return contexte


def _charger_contexte(request):
    """Relit le profil et vérifie le contexte avant chaque opération."""

    contexte = request.session.get(CONTEXTE_VERIFICATION)

    if not isinstance(contexte, dict):
        return None

    try:
        age = (
            timezone.now().timestamp()
            - float(contexte["cree_timestamp"])
        )

        if not 0 <= age < DUREE_CONTEXTE.total_seconds():
            raise ValueError

        if contexte["usage"] not in UsageCodeEmail.values:
            raise ValueError

        if contexte["backend"] not in settings.AUTHENTICATION_BACKENDS:
            raise ValueError

        proprietaire = Proprietaire.objects.select_related(
            "utilisateur",
        ).get(pk=contexte["proprietaire_id"])

        utilisateur = proprietaire.utilisateur

        if str(utilisateur.pk) != contexte["utilisateur_id"]:
            raise ValueError

        if not constant_time_compare(
            utilisateur.get_session_auth_hash(),
            contexte["auth_hash"],
        ):
            raise ValueError

    except (
        KeyError,
        TypeError,
        ValueError,
        OverflowError,
        Proprietaire.DoesNotExist,
        ValidationError,
    ):
        request.session.pop(CONTEXTE_VERIFICATION, None)
        return None

    if (
        not utilisateur.is_active
        or utilisateur.is_staff
        or utilisateur.is_superuser
        or not proprietaire.actif
    ):
        request.session.pop(CONTEXTE_VERIFICATION, None)

        raise PermissionDenied(
            "Cet espace propriétaire est indisponible."
        )

    return contexte, proprietaire


def _envoyer_depuis_contexte(request, contexte):
    """Envoie un code et conserve l'identifiant retourné en session."""

    try:
        demande = envoyer_code_email(
            proprietaire_id=contexte["proprietaire_id"],
            usage=contexte["usage"],
        )
    except ValidationError as erreur:
        contexte["erreur_envoi"] = " ".join(erreur.messages)
        request.session[CONTEXTE_VERIFICATION] = contexte
        return False

    contexte["demande_id"] = str(demande.pk)
    contexte["erreur_envoi"] = ""
    request.session[CONTEXTE_VERIFICATION] = contexte

    return True


def _afficher_verification(
    request,
    contexte,
    proprietaire,
    form,
):
    return render(
        request,
        "credit/verification_email.html",
        {
            "form": form,
            "email": proprietaire.email,
            "usage": contexte["usage"],
            "code_envoye": bool(contexte.get("demande_id")),
            "erreur_envoi": contexte.get("erreur_envoi", ""),
        },
    )


# ==================================================
# CONNEXION ET DÉCONNEXION
# ==================================================
@method_decorator(transaction.non_atomic_requests, name="dispatch")
@method_decorator(never_cache, name="dispatch")
class ConnexionProprietaireView(LoginView):
    """Valide le mot de passe puis prépare la vérification email."""

    template_name = "credit/connexion.html"
    authentication_form = ConnexionProprietaireForm

    def get_success_url(self):
        return str(reverse_lazy("credit:tableau_de_bord"))

    def form_valid(self, form):
        # Ne pas appeler super().form_valid(form) :
        # la session ne doit être ouverte qu'après le code.
        if self.request.user.is_authenticated:
            form.add_error(
                None,
                "Déconnectez-vous avant de démarrer une autre connexion.",
            )
            return self.form_invalid(form)

        utilisateur = form.get_user()

        if (
            utilisateur is None
            or not utilisateur.is_active
            or utilisateur.is_staff
            or utilisateur.is_superuser
        ):
            form.add_error(
                None,
                "Connexion impossible à cet espace propriétaire.",
            )
            return self.form_invalid(form)

        try:
            proprietaire = Proprietaire.objects.select_related(
                "utilisateur",
            ).get(utilisateur_id=utilisateur.pk)
        except Proprietaire.DoesNotExist:
            form.add_error(
                None,
                "Connexion impossible à cet espace propriétaire.",
            )
            return self.form_invalid(form)

        if not proprietaire.actif:
            form.add_error(
                None,
                "Connexion impossible à cet espace propriétaire.",
            )
            return self.form_invalid(form)

        if not proprietaire.email:
            form.add_error(
                None,
                "Votre espace ne possède pas encore d'adresse email. "
                "Contactez l'administrateur pour compléter votre profil.",
            )
            return self.form_invalid(form)

        backend = getattr(utilisateur, "backend", None)

        if backend not in settings.AUTHENTICATION_BACKENDS:
            form.add_error(
                None,
                "Connexion indisponible. Contactez l'administrateur.",
            )
            return self.form_invalid(form)

        # Reprise d'une inscription interrompue après validation
        # du mot de passe.
        usage = (
            UsageCodeEmail.CONNEXION
            if proprietaire.email_est_verifie
            else UsageCodeEmail.INSCRIPTION
        )

        contexte = _enregistrer_contexte(
            self.request,
            proprietaire,
            usage,
            backend,
        )

        _envoyer_depuis_contexte(self.request, contexte)

        return redirect("credit:verification_email")


class DeconnexionProprietaireView(LogoutView):
    """Ferme la session par POST uniquement."""

    next_page = reverse_lazy("credit:connexion")
    http_method_names = ["post", "options"]


# ==================================================
# INSCRIPTION
# ==================================================
@transaction.non_atomic_requests
@never_cache
@require_http_methods(["GET", "POST"])
def inscription(request):
    if request.user.is_authenticated:
        return redirect("credit:tableau_de_bord")

    if request.method == "POST":
        form = InscriptionProprietaireForm(request.POST)

        if form.is_valid():
            try:
                proprietaire = creer_compte_proprietaire(
                    **form.cleaned_data
                )
            except ValidationError as erreur:
                form.add_error(
                    None,
                    " ".join(erreur.messages),
                )
            else:
                backend = "django.contrib.auth.backends.ModelBackend"

                if backend not in settings.AUTHENTICATION_BACKENDS:
                    # Le compte reste créé ; le parcours pourra
                    # être repris depuis la connexion.
                    return redirect("credit:connexion")

                contexte = _enregistrer_contexte(
                    request,
                    proprietaire,
                    UsageCodeEmail.INSCRIPTION,
                    backend,
                )

                # Le service doit avoir terminé la transaction
                # de création avant cet envoi.
                _envoyer_depuis_contexte(request, contexte)

                return redirect("credit:verification_email")
    else:
        form = InscriptionProprietaireForm()

    return render(
        request,
        "credit/inscription.html",
        {"form": form},
    )


# ==================================================
# VALIDATION ET RENVOI DU CODE
# ==================================================
@transaction.non_atomic_requests
@never_cache
@require_http_methods(["GET", "POST"])
def verification_email(request):
    if request.user.is_authenticated:
        return redirect("credit:tableau_de_bord")

    resultat = _charger_contexte(request)

    if resultat is None:
        return redirect("credit:connexion")

    contexte, proprietaire = resultat

    if request.method == "POST":
        form = VerificationCodeEmailForm(request.POST)

        if form.is_valid():
            if not contexte.get("demande_id"):
                form.add_error(
                    None,
                    "Aucun code n'est disponible. "
                    "Demandez un nouvel envoi.",
                )
            else:
                try:
                    verifier_code_email(
                        proprietaire_id=contexte["proprietaire_id"],
                        demande_id=contexte["demande_id"],
                        usage=contexte["usage"],
                        code=form.cleaned_data["code"],
                    )
                except ValidationError as erreur:
                    form.add_error(
                        None,
                        " ".join(erreur.messages),
                    )
                else:
                    # Relit l'état du compte et du mot de passe
                    # avant d'ouvrir la session authentifiée.
                    resultat = _charger_contexte(request)

                    if resultat is None:
                        return redirect("credit:connexion")

                    contexte, proprietaire = resultat

                    if (
                        not proprietaire.email
                        or not proprietaire.email_est_verifie
                        or proprietaire.email_verifie_le is None
                    ):
                        request.session.pop(
                            CONTEXTE_VERIFICATION,
                            None,
                        )

                        raise PermissionDenied(
                            "La vérification de votre adresse email "
                            "n'a pas pu être confirmée. Reconnectez-vous."
                        )

                    # Prépare la preuve avant l'ouverture de la session.
                    preuve = {
                        "utilisateur_id": str(
                            proprietaire.utilisateur_id
                        ),
                        "email": proprietaire.email,
                        "email_verifie_le": (
                            proprietaire.email_verifie_le.isoformat()
                        ),
                    }

                    auth_login(
                        request,
                        proprietaire.utilisateur,
                        backend=contexte["backend"],
                    )

                    request.session.pop(
                        CONTEXTE_VERIFICATION,
                        None,
                    )
                    request.session[PREUVE_CONNEXION] = preuve

                    return redirect("credit:tableau_de_bord")
    else:
        form = VerificationCodeEmailForm()

    return _afficher_verification(
        request,
        contexte,
        proprietaire,
        form,
    )


@transaction.non_atomic_requests
@never_cache
@require_POST
def renvoyer_code_email(request):
    if request.user.is_authenticated:
        return redirect("credit:tableau_de_bord")

    resultat = _charger_contexte(request)

    if resultat is None:
        return redirect("credit:connexion")

    contexte, proprietaire = resultat

    _envoyer_depuis_contexte(request, contexte)

    return redirect("credit:verification_email")


# ==================================================
# ACCÈS AUX DONNÉES PROPRIÉTAIRES
# ==================================================
def _proprietaire_de_la_requete(request):
    """Contrôle le profil et la preuve de vérification de la session."""

    if (
        not request.user.is_authenticated
        or not request.user.is_active
        or request.user.is_staff
        or request.user.is_superuser
    ):
        raise PermissionDenied(
            "Cet espace propriétaire est indisponible."
        )

    try:
        proprietaire = Proprietaire.objects.select_related(
            "utilisateur",
        ).get(
            utilisateur_id=request.user.pk,
        )
    except Proprietaire.DoesNotExist:
        raise PermissionDenied(
            "Aucun espace propriétaire n'est associé à ce compte."
        ) from None

    if (
        not proprietaire.actif
        or not proprietaire.utilisateur.is_active
    ):
        raise PermissionDenied(
            "Votre accès à cet espace est désactivé."
        )

    preuve = request.session.get(PREUVE_CONNEXION)

    if not isinstance(preuve, dict):
        raise PermissionDenied(
            "Reconnectez-vous et validez le code reçu par email."
        )

    if (
        not proprietaire.email
        or not proprietaire.email_est_verifie
        or proprietaire.email_verifie_le is None
    ):
        raise PermissionDenied(
            "Votre adresse email doit être vérifiée."
        )

    if (
        preuve.get("utilisateur_id")
        != str(proprietaire.utilisateur_id)
        or preuve.get("email") != proprietaire.email
        or preuve.get("email_verifie_le")
        != proprietaire.email_verifie_le.isoformat()
    ):
        raise PermissionDenied(
            "Votre vérification n'est plus valable. Reconnectez-vous."
        )

    return proprietaire


# ==================================================
# TABLEAU DE BORD PROPRIÉTAIRE
# ==================================================
@never_cache
@login_required(login_url="credit:connexion")
@require_GET
def tableau_de_bord(request):
    """Affiche les indicateurs de l'espace propriétaire connecté."""

    proprietaire = _proprietaire_de_la_requete(request)

    # Les fiches inactives restent incluses :
    # leur désactivation ne supprime pas les dettes.
    clients = Client.objects.filter(
        proprietaire=proprietaire,
    )

    fournisseurs = Fournisseur.objects.filter(
        proprietaire=proprietaire,
    )

    dettes_clients = Dette.objects.filter(
        client__proprietaire=proprietaire,
    )

    dettes_fournisseurs = DetteFournisseur.objects.filter(
        fournisseur__proprietaire=proprietaire,
    )

    # Les mouvements annulés sont exclus des indicateurs.
    encaissements = Paiement.objects.filter(
        dette__client__proprietaire=proprietaire,
        statut=StatutPaiement.VALIDE,
    )

    reglements = ReglementFournisseur.objects.filter(
        dette__fournisseur__proprietaire=proprietaire,
        statut=StatutPaiement.VALIDE,
    )

    # Les sommes sont calculées séparément.
    total_dettes_clients = (
        dettes_clients.aggregate(
            total=Sum("montant"),
        )["total"]
        or ZERO
    )

    total_encaissements = (
        encaissements.aggregate(
            total=Sum("montant"),
        )["total"]
        or ZERO
    )

    total_dettes_fournisseurs = (
        dettes_fournisseurs.aggregate(
            total=Sum("montant"),
        )["total"]
        or ZERO
    )

    total_reglements = (
        reglements.aggregate(
            total=Sum("montant"),
        )["total"]
        or ZERO
    )

    reste_a_recevoir = (
        total_dettes_clients - total_encaissements
    )

    reste_a_payer = (
        total_dettes_fournisseurs - total_reglements
    )

    # La période utilise la date métier du mouvement.
    aujourd_hui = timezone.localdate()
    debut_mois = aujourd_hui.replace(day=1)

    if debut_mois.month == 12:
        debut_mois_suivant = debut_mois.replace(
            year=debut_mois.year + 1,
            month=1,
        )
    else:
        debut_mois_suivant = debut_mois.replace(
            month=debut_mois.month + 1,
        )

    encaissements_du_mois = (
        encaissements.filter(
            date_paiement__gte=debut_mois,
            date_paiement__lt=debut_mois_suivant,
        ).aggregate(
            total=Sum("montant"),
        )["total"]
        or ZERO
    )

    reglements_du_mois = (
        reglements.filter(
            date_paiement__gte=debut_mois,
            date_paiement__lt=debut_mois_suivant,
        ).aggregate(
            total=Sum("montant"),
        )["total"]
        or ZERO
    )

    # Cinq derniers mouvements validés, toutes périodes confondues.
    derniers_encaissements = (
        encaissements
        .select_related("dette__client")
        .order_by("-date_paiement", "-pk")[:5]
    )

    derniers_reglements = (
        reglements
        .select_related("dette__fournisseur")
        .order_by("-date_paiement", "-pk")[:5]
    )

    from .echeance_services import contexte_echeances
    from .planification_services import contexte_planning_tableau

    contexte = {
        "proprietaire": proprietaire,
        "nombre_clients": clients.count(),
        "nombre_fournisseurs": fournisseurs.count(),
        "reste_a_recevoir": reste_a_recevoir,
        "reste_a_payer": reste_a_payer,
        "encaissements_du_mois": encaissements_du_mois,
        "reglements_du_mois": reglements_du_mois,
        "derniers_encaissements": derniers_encaissements,
        "derniers_reglements": derniers_reglements,
        "mois_reference": debut_mois,
        "echeances": contexte_echeances(proprietaire),
        "planning_tableau": contexte_planning_tableau(proprietaire),
    }

    return render(
        request,
        "credit/tableau_de_bord.html",
        contexte,
    )
