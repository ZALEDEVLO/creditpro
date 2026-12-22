"""Pages publiques de presentation, sans creation de compte ni paiement."""

from django.shortcuts import render
from django.views.decorators.http import require_safe


@require_safe
def accueil_public(request):
    return render(
        request,
        "credit/public/accueil.html",
    )
