"""
Services des codes email de CréditPro.

Ces services ne connectent jamais l'utilisateur.

Les contrôleurs doivent fournir les identifiants depuis
un contexte de vérification enregistré côté serveur, et non
depuis des champs librement envoyés par le navigateur.

Ne pas envelopper ces appels dans une transaction externe :
les compteurs doivent rester enregistrés même si le service
refuse ensuite une vérification.

L'envoi d'email est effectué hors transaction.
"""

from datetime import timedelta
import re
import secrets
from smtplib import SMTPException
import uuid

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.mail import send_mail
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone

from .models import (
    CodeVerificationEmail,
    Proprietaire,
    UsageCodeEmail,
)


DUREE_CODE = timedelta(minutes=5)
DELAI_RENVOI = timedelta(seconds=60)
DUREE_FENETRE = timedelta(hours=1)

MAX_ENVOIS_PAR_FENETRE = 5
MAX_ECHECS_PAR_FENETRE = 10
MAX_TENTATIVES_PAR_CODE = 5


# ==================================================
# CONTRÔLES COMMUNS
# ==================================================
def _valider_usage(usage):
    if usage not in UsageCodeEmail.values:
        raise ValidationError(
            "Usage de vérification invalide.",
            code="usage_invalide",
        )


def _proprietaire_verrouille(proprietaire_id):
    try:
        proprietaire = Proprietaire.objects.select_for_update().get(
            pk=proprietaire_id,
        )
    except Proprietaire.DoesNotExist:
        raise PermissionDenied(
            "Cet espace propriétaire est indisponible."
        ) from None

    utilisateur = proprietaire.utilisateur

    if (
        not utilisateur.is_active
        or utilisateur.is_staff
        or utilisateur.is_superuser
        or not proprietaire.actif
    ):
        raise PermissionDenied(
            "Cet espace propriétaire est indisponible."
        )

    return proprietaire


def _email_autorise(proprietaire, usage):
    email = (proprietaire.email or "").strip().lower()

    if not email:
        raise ValidationError(
            "Une adresse email est nécessaire.",
            code="email_manquant",
        )

    validate_email(email)

    if usage == UsageCodeEmail.CONNEXION:
        if not proprietaire.email_est_verifie:
            raise ValidationError(
                "L'adresse email doit d'abord être vérifiée.",
                code="email_non_verifie",
            )

    elif proprietaire.email_est_verifie:
        raise ValidationError(
            "Cette adresse email est déjà vérifiée.",
            code="email_deja_verifie",
        )

    return email


def _actualiser_fenetre(proprietaire, maintenant):
    debut = proprietaire.codes_fenetre_debut

    if debut is None or maintenant >= debut + DUREE_FENETRE:
        proprietaire.codes_fenetre_debut = maintenant
        proprietaire.codes_envois_fenetre = 0
        proprietaire.codes_echecs_fenetre = 0
        proprietaire.codes_bloque_jusqua = None

    elif (
        proprietaire.codes_bloque_jusqua is not None
        and maintenant >= proprietaire.codes_bloque_jusqua
    ):
        proprietaire.codes_bloque_jusqua = None


def _verifier_blocage(proprietaire, maintenant):
    if (
        proprietaire.codes_bloque_jusqua is not None
        and maintenant < proprietaire.codes_bloque_jusqua
    ):
        raise ValidationError(
            "Trop de tentatives. Réessayez plus tard.",
            code="verification_bloquee",
        )


def _sauver_compteurs(proprietaire):
    proprietaire.save(update_fields=[
        "codes_fenetre_debut",
        "codes_envois_fenetre",
        "codes_echecs_fenetre",
        "codes_bloque_jusqua",
        "modifie_le",
    ])


def _empreinte_source(demande_id, code):
    # Lie l'empreinte à cette demande précise.
    return f"{demande_id}:{code}"


# ==================================================
# ENVOI D'UN CODE
# ==================================================
def envoyer_code_email(*, proprietaire_id, usage):
    """
    Prépare une demande, envoie le message hors transaction,
    puis confirme l'état de la demande.

    Retourne la demande, jamais le code en clair.

    Un succès signifie que le backend a accepté le message,
    pas que sa livraison dans la boîte email est garantie.

    Ne pas appeler depuis une transaction externe.
    """

    _valider_usage(usage)

    # Génération et hachage avant l'ouverture de la transaction.
    code = f"{secrets.randbelow(1_000_000):06d}"
    demande_id = uuid.uuid4()

    code_hache = make_password(
        _empreinte_source(demande_id, code),
    )

    # --------------------------------------------------
    # PHASE 1 : enregistrer la demande et les compteurs
    # --------------------------------------------------
    with transaction.atomic(durable=True):
        proprietaire = _proprietaire_verrouille(proprietaire_id)

        maintenant = timezone.now()
        email = _email_autorise(proprietaire, usage)

        _actualiser_fenetre(proprietaire, maintenant)
        _verifier_blocage(proprietaire, maintenant)

        if (
            proprietaire.codes_envois_fenetre
            >= MAX_ENVOIS_PAR_FENETRE
        ):
            raise ValidationError(
                "La limite de demandes de codes est atteinte. "
                "Réessayez plus tard.",
                code="limite_envois",
            )

        # Inclut les demandes dont l'envoi a échoué.
        derniere_demande = (
            CodeVerificationEmail.objects.filter(
                proprietaire=proprietaire,
            )
            .order_by("-cree_le", "-pk")
            .first()
        )

        if (
            derniere_demande is not None
            and maintenant
            < derniere_demande.cree_le + DELAI_RENVOI
        ):
            raise ValidationError(
                "Attendez 60 secondes avant de demander un nouveau code.",
                code="renvoi_trop_rapide",
            )

        # Invalide les demandes encore ouvertes, y compris
        # une éventuelle demande en cours d'envoi.
        CodeVerificationEmail.objects.filter(
            proprietaire=proprietaire,
            utilise_le__isnull=True,
            invalide_le__isnull=True,
        ).update(invalide_le=maintenant)

        demande = CodeVerificationEmail(
            id=demande_id,
            proprietaire=proprietaire,
            usage=usage,
            email_destinataire=email,
            code_hache=code_hache,
            expire_le=maintenant + DUREE_CODE,
        )

        demande.full_clean()
        demande.save()

        proprietaire.codes_envois_fenetre += 1
        _sauver_compteurs(proprietaire)

        nom_proprietaire = proprietaire.nom

    # envoye_le reste à None :
    # la demande n'est pas encore utilisable.

    # --------------------------------------------------
    # PHASE 2 : envoyer hors transaction
    # --------------------------------------------------
    message = (
        f"Bonjour {nom_proprietaire},\n\n"
        f"Votre code CréditPro est : {code}\n\n"
        "Il est valable pendant 5 minutes et ne peut être utilisé "
        "qu'une seule fois.\n"
        "Ne communiquez ce code à personne.\n\n"
        "Si vous n'avez pas demandé ce code, ignorez ce message."
    )

    try:
        nombre_messages = send_mail(
            subject="Votre code de vérification CréditPro",
            message=message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[email],
            fail_silently=False,
        )
    except (SMTPException, OSError):
        nombre_messages = 0

    date_resultat = timezone.now()
    erreur = None

    # --------------------------------------------------
    # PHASE 3 : relire et finaliser la demande
    # --------------------------------------------------
    with transaction.atomic(durable=True):
        # Même ordre de verrouillage que dans la vérification :
        # propriétaire, puis demande.
        proprietaire = Proprietaire.objects.select_for_update().get(
            pk=proprietaire_id,
        )

        demande = (
            CodeVerificationEmail.objects
            .select_for_update()
            .get(
                pk=demande_id,
                proprietaire=proprietaire,
                usage=usage,
            )
        )

        utilisateur = proprietaire.utilisateur
        maintenant = timezone.now()

        if nombre_messages != 1:
            if demande.invalide_le is None:
                demande.invalide_le = maintenant
                demande.save(update_fields=["invalide_le"])

            erreur = ValidationError(
                "L'envoi du code a échoué. "
                "Réessayez après le délai de renvoi.",
                code="envoi_email_echoue",
            )

        else:
            # Trace l'acceptation par le backend, sans réactiver
            # une demande invalidée pendant l'envoi.
            demande.envoye_le = date_resultat
            demande.expire_le = date_resultat + DUREE_CODE

            if (
                proprietaire.code_dernier_envoi_le is None
                or date_resultat > proprietaire.code_dernier_envoi_le
            ):
                proprietaire.code_dernier_envoi_le = date_resultat
                proprietaire.save(update_fields=[
                    "code_dernier_envoi_le",
                    "modifie_le",
                ])

            if (
                not utilisateur.is_active
                or utilisateur.is_staff
                or utilisateur.is_superuser
                or not proprietaire.actif
            ):
                erreur = ValidationError(
                    "Cet espace propriétaire est indisponible.",
                    code="espace_indisponible",
                )

            elif (
                demande.utilise_le is not None
                or demande.invalide_le is not None
                or demande.tentatives >= MAX_TENTATIVES_PAR_CODE
            ):
                erreur = ValidationError(
                    "Cette demande n'est plus disponible. "
                    "Utilisez le code de la demande la plus récente.",
                    code="demande_indisponible",
                )

            else:
                try:
                    email_actuel = _email_autorise(
                        proprietaire,
                        usage,
                    )
                except ValidationError:
                    erreur = ValidationError(
                        "Le profil a changé pendant l'envoi. "
                        "Reprenez la vérification.",
                        code="profil_modifie",
                    )
                else:
                    if email_actuel != demande.email_destinataire:
                        erreur = ValidationError(
                            "L'adresse email a changé. "
                            "Demandez un nouveau code.",
                            code="email_modifie",
                        )

                    elif (
                        proprietaire.codes_bloque_jusqua is not None
                        and maintenant
                        < proprietaire.codes_bloque_jusqua
                    ):
                        erreur = ValidationError(
                            "Trop de tentatives. Réessayez plus tard.",
                            code="verification_bloquee",
                        )

                    elif maintenant >= demande.expire_le:
                        erreur = ValidationError(
                            "Ce code est déjà expiré. "
                            "Demandez un nouveau code.",
                            code="code_indisponible",
                        )

            if erreur is not None and demande.invalide_le is None:
                demande.invalide_le = maintenant

            demande.save(update_fields=[
                "envoye_le",
                "expire_le",
                "invalide_le",
            ])

    # Le refus intervient après validation des écritures.
    if erreur is not None:
        raise erreur

    return demande


# ==================================================
# VÉRIFICATION D'UN CODE
# ==================================================
def verifier_code_email(
    *,
    proprietaire_id,
    demande_id,
    usage,
    code,
):
    """
    Vérifie et consomme le code.

    Retourne le propriétaire après validation.
    Ne crée aucune session de connexion.

    Ne pas appeler depuis une transaction externe.
    """

    _valider_usage(usage)

    try:
        identifiant = uuid.UUID(str(demande_id))
    except (ValueError, TypeError, AttributeError):
        raise ValidationError(
            "Cette demande de vérification est invalide.",
            code="demande_invalide",
        ) from None

    erreur = None

    with transaction.atomic(durable=True):
        proprietaire = _proprietaire_verrouille(proprietaire_id)

        maintenant = timezone.now()
        email = _email_autorise(proprietaire, usage)

        _actualiser_fenetre(proprietaire, maintenant)
        _verifier_blocage(proprietaire, maintenant)

        try:
            demande = (
                CodeVerificationEmail.objects
                .select_for_update()
                .get(
                    pk=identifiant,
                    proprietaire=proprietaire,
                    usage=usage,
                )
            )
        except CodeVerificationEmail.DoesNotExist:
            raise ValidationError(
                "Cette demande de vérification est introuvable.",
                code="demande_introuvable",
            ) from None

        if demande.email_destinataire != email:
            demande.invalide_le = maintenant
            demande.save(update_fields=["invalide_le"])

            erreur = ValidationError(
                "L'adresse email a changé. Demandez un nouveau code.",
                code="email_modifie",
            )

        elif not demande.est_utilisable:
            erreur = ValidationError(
                "Ce code est expiré, déjà utilisé ou indisponible.",
                code="code_indisponible",
            )

        else:
            format_valide = (
                isinstance(code, str)
                and re.fullmatch(r"[0-9]{6}", code) is not None
            )

            code_correct = (
                format_valide
                and check_password(
                    _empreinte_source(demande.pk, code),
                    demande.code_hache,
                )
            )

            if not code_correct:
                demande.tentatives += 1
                proprietaire.codes_echecs_fenetre += 1

                if demande.tentatives >= MAX_TENTATIVES_PAR_CODE:
                    demande.invalide_le = maintenant

                if (
                    proprietaire.codes_echecs_fenetre
                    >= MAX_ECHECS_PAR_FENETRE
                ):
                    proprietaire.codes_bloque_jusqua = (
                        proprietaire.codes_fenetre_debut
                        + DUREE_FENETRE
                    )

                demande.save(update_fields=[
                    "tentatives",
                    "invalide_le",
                ])

                erreur = ValidationError(
                    "Code incorrect ou nombre de tentatives atteint.",
                    code="code_incorrect",
                )

            else:
                demande.utilise_le = maintenant
                demande.save(update_fields=["utilise_le"])

                if usage == UsageCodeEmail.INSCRIPTION:
                    proprietaire.email_verifie_le = maintenant
                    proprietaire.save(update_fields=[
                        "email_verifie_le",
                        "modifie_le",
                    ])

        _sauver_compteurs(proprietaire)

    # Ne pas lever ce refus dans le bloc atomic :
    # les tentatives et les invalidations doivent être conservées.
    if erreur is not None:
        raise erreur

    return proprietaire