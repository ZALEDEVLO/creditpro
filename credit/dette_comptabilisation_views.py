from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods

from .abonnement_acces_services import exiger_ecriture_metier
from .dette_views import _dette_autorisee
from .paiement_services import comptabiliser_dette
from .views import _proprietaire_de_la_requete


@never_cache
@login_required(login_url="credit:connexion")
@require_http_methods(["GET", "POST"])
@csrf_protect
def dette_comptabiliser(request, pk):
    proprietaire = _proprietaire_de_la_requete(request)
    dette = _dette_autorisee(proprietaire, pk)
    exiger_ecriture_metier(proprietaire)
    erreur = ""
    statut = 200

    if request.method == "POST":
        if request.POST.getlist("confirmer") != ["oui"]:
            erreur = "La confirmation explicite est obligatoire."
            statut = 400
        else:
            try:
                comptabiliser_dette(
                    proprietaire_id=proprietaire.pk,
                    dette_id=dette.pk,
                )
            except ValidationError as exc:
                erreur = " ".join(exc.messages)
                dette.refresh_from_db()
                statut = 400
            else:
                return redirect("credit:dette_liste")

    return render(
        request,
        "credit/dettes/comptabilisation.html",
        {"proprietaire": proprietaire, "dette": dette, "erreur": erreur},
        status=statut,
    )
