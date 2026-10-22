"""Reception IPN PayDunya test/live, sans donnees brutes en base.

Le hash SHA-512 documente est constant par MasterKey : il ne signe
pas chaque champ. La consultation API reste obligatoire.
"""
import hashlib
import hmac
import json
import re
from uuid import UUID

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, RequestDataTooBig, ValidationError
from django.db import DatabaseError, transaction
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .abonnement_attribution_services import attribuer_periode_transaction as attribuer_periode_transaction_test
from .models import (
    EvenementIPNAbonnement, TransactionAbonnement, Proprietaire,
    NotificationAbonnement, TypeNotificationAbonnement,
)
from .paydunya_services import ErreurPayDunya
from .paydunya_verification_services import verifier_paiement_abonnement as verifier_paiement_abonnement_test
from .paydunya_configuration import paiement_active, attribution_active, mode_configure, environnement_configure
from .paydunya_protocol import token_valide


MAX_CORPS = 131072


def _objet_sans_doublons(paires):
    resultat = {}
    for cle, valeur in paires:
        if cle in resultat:
            raise ValueError("cle_dupliquee")
        resultat[cle] = valeur
    return resultat


def _lire_notification(request):
    if request.content_type != "application/x-www-form-urlencoded":
        raise ValidationError("format_non_accepte")
    try:
        if len(request.body) > MAX_CORPS:
            raise ValidationError("corps_trop_volumineux")
        post = request.POST
        champs = {
            "hash": "data[hash]",
            "mode": "data[mode]",
            "statut": "data[status]",
            "code": "data[response_code]",
            "token": "data[invoice][token]",
            "transaction_id": "data[custom_data][transaction_abonnement_id]",
        }
        # Certains emetteurs encodent l'objet data en chaine JSON.
        if "data" in post:
            if len(post.getlist("data")) != 1 or any(k.startswith("data[") for k in post):
                raise ValidationError("format_ambigu")
            data = json.loads(
                post["data"], object_pairs_hook=_objet_sans_doublons)
            if not isinstance(data, dict):
                raise ValidationError("structure_invalide")
            facture = data.get("invoice")
            custom = data.get("custom_data")
            if not isinstance(facture, dict):
                raise ValidationError("facture_absente")
            valeurs = {
                "hash": data.get("hash"), "mode": data.get("mode"),
                "statut": data.get("status"), "code": data.get("response_code"),
                "token": facture.get("token"),
                "transaction_id": custom.get("transaction_abonnement_id") if isinstance(custom, dict) else None,
            }
        else:
            valeurs = {}
            for nom, cle in champs.items():
                elements = post.getlist(cle)
                if len(elements) > 1:
                    raise ValidationError("champ_duplique")
                valeurs[nom] = elements[0] if elements else None
    except (ValueError, UnicodeError, RecursionError, RequestDataTooBig):
        raise ValidationError("notification_illisible") from None
    if valeurs["mode"] != mode_configure() or valeurs["code"] != "00":
        raise ValidationError("mode_ou_code_invalide")
    if not isinstance(valeurs["statut"], str) or valeurs["statut"] not in {
        "pending", "completed", "cancelled", "failed",
    }:
        raise ValidationError("statut_invalide")
    token = valeurs["token"]
    if not token_valide(token, mode_configure()):
        raise ValidationError("token_invalide")
    empreinte = valeurs["hash"]
    if not isinstance(empreinte, str) or not re.fullmatch(r"[a-fA-F0-9]{128}", empreinte):
        raise ValidationError("hash_invalide")
    if valeurs["transaction_id"] is not None:
        try:
            valeurs["transaction_id"] = str(
                UUID(str(valeurs["transaction_id"])))
        except (ValueError, TypeError, AttributeError):
            raise ValidationError("reference_invalide") from None
    return valeurs


def _terminer(evenement, resultat, code=""):
    EvenementIPNAbonnement.objects.filter(pk=evenement.pk).update(
        resultat=resultat, code_diagnostic=code, traite_le=timezone.now(),
    )




def _signaler_attribution_desactivee(paiement):
    # Meme ordre de verrouillage que les services : proprietaire puis tentative.
    with transaction.atomic():
        Proprietaire.objects.select_for_update().get(pk=paiement.proprietaire_id)
        courant = TransactionAbonnement.objects.select_for_update().get(pk=paiement.pk)
        if courant.statut != "payee" or courant.abonnement_id:
            return False
        courant.a_verifier = True
        if not courant.motif_verification or courant.motif_verification.startswith((
            "Attribution abonnement : ", "Attribution sandbox : ",
        )):
            courant.motif_verification = "Attribution abonnement : attribution_desactivee"
        courant.save(update_fields=["a_verifier", "motif_verification", "modifie_le"])
        NotificationAbonnement.objects.get_or_create(
            transaction=courant,
            type_notification=TypeNotificationAbonnement.VERIFICATION_REQUISE,
        )
        return True


@transaction.non_atomic_requests
@csrf_exempt
@never_cache
@require_POST
def paydunya_ipn(request):
    """Endpoint serveur, sans session. Ne pas appliquer csrf_exempt ailleurs."""
    if not paiement_active():
        return JsonResponse({"recu": False, "code": "ipn_desactive"}, status=503)
    master = getattr(settings, "PAYDUNYA_MASTER_KEY", "")
    if not isinstance(master, str) or not master.strip():
        return JsonResponse({"recu": False, "code": "configuration_incomplete"}, status=503)
    try:
        valeurs = _lire_notification(request)
    except ValidationError:
        return JsonResponse({"recu": False, "code": "notification_invalide"}, status=400)
    attendu = hashlib.sha512(master.strip().encode("utf-8")).hexdigest()
    if not hmac.compare_digest(attendu, valeurs["hash"].lower()):
        return JsonResponse({"recu": False, "code": "hash_non_valide"}, status=403)

    # Retrouver uniquement une facture deja rattachee a une transaction locale.
    paiement = TransactionAbonnement.objects.filter(
        environnement=environnement_configure(), reference_prestataire=valeurs["token"],
    ).first()
    if paiement is None:
        # IPN possible avant que le resultat de creation soit persiste.
        # Ne jamais rattacher un token a partir du seul contenu de l'IPN.
        return JsonResponse({"recu": False, "code": "facture_non_rattachee"}, status=503)
    if valeurs["transaction_id"] is not None and valeurs["transaction_id"] != str(paiement.pk):
        return JsonResponse({"recu": False, "code": "reference_non_correspondante"}, status=400)
    try:
        with transaction.atomic():
            evenement = EvenementIPNAbonnement.objects.create(
                transaction=paiement, statut_annonce=valeurs["statut"],
            )
            TransactionAbonnement.objects.filter(pk=paiement.pk).update(
                dernier_ipn_valide_le=timezone.now(),
            )
        # Aucun verrou de base conserve pendant la verification API.
        try:
            paiement, _ = verifier_paiement_abonnement_test(
                proprietaire_id=paiement.proprietaire_id, transaction_id=paiement.pk,
            )
        except (ErreurPayDunya, ValidationError, ImproperlyConfigured):
            _terminer(evenement, "a_verifier", "consultation_non_aboutie")
            return JsonResponse({"recu": True, "code": "verification_non_aboutie"}, status=503)
        if paiement.statut == "payee" and not attribution_active():
            if _signaler_attribution_desactivee(paiement):
                _terminer(evenement, "a_verifier", "attribution_desactivee")
                return JsonResponse(
                    {"recu": True, "code": "paiement_confirme_attribution_desactivee"},
                    status=503 if mode_configure() == "live" else 200,
                )
        if paiement.statut == "payee" and attribution_active():
            try:
                attribuer_periode_transaction_test(
                    proprietaire_id=paiement.proprietaire_id, transaction_id=paiement.pk,
                )
            except (ValidationError, ImproperlyConfigured):
                paiement.refresh_from_db()
                if paiement.motif_verification.startswith("Paiement supplementaire : "):
                    _terminer(evenement, "a_verifier", "paiement_supplementaire")
                    # Le paiement est connu ; une repetition IPN ne remboursera pas.
                    return JsonResponse({"recu": True, "code": "paiement_supplementaire"})
                _terminer(evenement, "a_verifier", "attribution_bloquee")
                # Le paiement est verifie, l'alerte d'attribution est persistante.
                # Compatibilite sandbox : diagnostic conserve et accuse HTTP 200.
                # Live : 503 signale qu'un traitement/reessai reste necessaire.
                return JsonResponse(
                    {"recu": True, "code": "paiement_verifie_attribution_a_examiner"},
                    status=503 if mode_configure() == "live" else 200,
                )
        _terminer(evenement, "traite")
    except DatabaseError:
        return JsonResponse({"recu": False, "code": "stockage_indisponible"}, status=503)
    return JsonResponse({"recu": True, "code": "notification_traitee"})
