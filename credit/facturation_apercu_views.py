"""Telechargement d'un apercu PDF prive, sans emission ni ecriture."""
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import transaction
from django.http import Http404, HttpResponse, JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from .models import DossierFacturationAbonnement
from .views import _proprietaire_de_la_requete
from .facturation_apercu_services import generer_apercu_dossier_pdf


@transaction.non_atomic_requests
@never_cache
@login_required(login_url="credit:connexion")
@require_GET
def dossier_facturation_apercu(request, pk):
    if getattr(settings, "FACTURATION_APERCU_ENABLED", False) is not True:
        return JsonResponse({"code": "apercu_desactive"}, status=503)
    proprietaire = _proprietaire_de_la_requete(request)
    try:
        pdf = generer_apercu_dossier_pdf(proprietaire_id=proprietaire.pk, dossier_id=pk)
    except DossierFacturationAbonnement.DoesNotExist:
        raise Http404("Dossier introuvable.") from None
    except ImproperlyConfigured:
        return JsonResponse({"code": "apercu_indisponible"}, status=503)
    except ValidationError:
        return JsonResponse({"code": "dossier_a_verifier"}, status=409)
    reponse = HttpResponse(pdf, content_type="application/pdf")
    reponse["Content-Disposition"] = 'attachment; filename="apercu-' + str(pk) + '.pdf"'
    reponse["Referrer-Policy"] = "no-referrer"
    reponse["X-Content-Type-Options"] = "nosniff"
    reponse["X-Frame-Options"] = "DENY"
    return reponse
