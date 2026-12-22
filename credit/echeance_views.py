from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods

from .abonnement_acces_services import exiger_ecriture_metier
from .echeance_forms import EcheanceDetteForm
from .echeance_services import modifier_echeance
from .models import Dette, DetteFournisseur
from .views import _proprietaire_de_la_requete


@never_cache
@login_required(login_url="credit:connexion")
@require_http_methods(["GET", "POST"])
@csrf_protect
def echeance_modifier(request, pk, circuit):
    proprietaire = _proprietaire_de_la_requete(request)
    if circuit == "client":
        modele, relation, detail = Dette, "client", "credit:dette_detail"
    elif circuit == "fournisseur":
        modele, relation, detail = DetteFournisseur, "fournisseur", "credit:dette_fournisseur_detail"
    else:
        raise Http404("Circuit introuvable.")
    dette = get_object_or_404(modele, pk=pk, **{relation + "__proprietaire": proprietaire})
    exiger_ecriture_metier(proprietaire)
    statut = 200
    lecture_seule = dette.comptabilisee_le is not None
    form = EcheanceDetteForm(request.POST if request.method == "POST" else None,
                             initial={"date_echeance": dette.date_echeance})
    if request.method == "POST":
        valide = form.is_valid()
        if "date_echeance" not in request.POST:
            form.add_error(None, "Le champ d’échéance doit être transmis, même vide.")
            valide = False
        if valide:
            try:
                modifier_echeance(proprietaire_id=proprietaire.pk, dette_id=dette.pk,
                                   circuit=circuit, date_echeance=form.cleaned_data["date_echeance"])
            except ValidationError as exc:
                form.add_error(None, " ".join(exc.messages))
                statut = 400
            else:
                return redirect(detail, pk=dette.pk)
        else:
            statut = 400
    return render(request, "credit/dettes/echeance_formulaire.html", {
        "proprietaire": proprietaire, "dette": dette, "form": form,
        "detail_route": detail, "lecture_seule": lecture_seule,
    }, status=statut)
