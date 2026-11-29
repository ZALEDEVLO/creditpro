from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from .ma_boutique_services import boutique_visible_pour, proprietaire_boutique_configure, url_depart_sso
from .views import _proprietaire_de_la_requete


@never_cache
@require_GET
def preparation(request):
    if proprietaire_boutique_configure() is None:
        raise Http404
    if not request.user.is_authenticated:
        return redirect("credit:connexion")
    proprietaire = _proprietaire_de_la_requete(request)
    if not boutique_visible_pour(proprietaire):
        raise Http404
    destination = url_depart_sso()
    if destination is not None:
        reponse = redirect(destination)
        reponse["Referrer-Policy"] = "no-referrer"
        reponse["X-Robots-Tag"] = "noindex, nofollow"
        return reponse
    reponse = render(
        request,
        "credit/ma_boutique_preparation.html",
        {"proprietaire": proprietaire},
        status=503,
    )
    reponse["X-Robots-Tag"] = "noindex, nofollow"
    return reponse
