"""Reception IPN PayTech : stockage uniquement, aucune confirmation HTTP."""
import json

from django.core.exceptions import ImproperlyConfigured, RequestDataTooBig, TooManyFieldsSent, ValidationError
from django.db import DatabaseError, transaction
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .paytech_ipn_protocol import analyser_notification_paytech
from .paytech_services import _objet_sans_doublons
from .paytech_ipn_services import exiger_reception_production, enregistrer_annonce_paytech


@transaction.non_atomic_requests
@csrf_exempt
@never_cache
@require_POST
def paytech_ipn(request):
    try:
        exiger_reception_production()
    except ImproperlyConfigured:
        return JsonResponse({"recu": False, "code": "reception_desactivee"}, status=503)
    try:
        taille = request.META.get("CONTENT_LENGTH", "")
        if taille.isdigit() and int(taille) > 131072:
            return JsonResponse({"recu": False, "code": "corps_trop_volumineux"}, status=413)
        if len(request.body) > 131072:
            return JsonResponse({"recu": False, "code": "corps_trop_volumineux"}, status=413)
        if request.content_type == "application/json":
            donnees = json.loads(request.body, object_pairs_hook=_objet_sans_doublons)
        elif request.content_type == "application/x-www-form-urlencoded":
            donnees = request.POST
        else:
            return JsonResponse({"recu": False, "code": "format_non_accepte"}, status=415)
        annonce = analyser_notification_paytech(donnees)
        enregistrer_annonce_paytech(annonce)
    except RequestDataTooBig:
        return JsonResponse({"recu": False, "code": "corps_trop_volumineux"}, status=413)
    except (ValueError, UnicodeError, RecursionError, TooManyFieldsSent):
        return JsonResponse({"recu": False, "code": "notification_illisible"}, status=400)
    except ValidationError:
        return JsonResponse({"recu": False, "code": "notification_non_acceptee"}, status=403)
    except ImproperlyConfigured:
        return JsonResponse({"recu": False, "code": "configuration_incomplete"}, status=503)
    except DatabaseError:
        return JsonResponse({"recu": False, "code": "stockage_non_abouti"}, status=503)
    return JsonResponse({"recu": True, "mise_en_file": True, "confirmation_paiement": False, "attribution": False})
