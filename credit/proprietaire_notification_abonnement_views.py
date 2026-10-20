"""Notifications du proprietaire : consultation sans ecriture, lecture en POST."""
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_GET, require_POST

from .abonnement_acces_services import ecriture_metier_autorisee
from .models import NotificationAbonnement
from .views import _proprietaire_de_la_requete


@never_cache
@login_required(login_url="credit:connexion")
@require_GET
def proprietaire_notifications(request):
    proprietaire = _proprietaire_de_la_requete(request)
    notifications = (
        NotificationAbonnement.objects
        .filter(transaction__proprietaire=proprietaire)
        .select_related("transaction")
        .order_by("-cree_le", "-pk")
    )
    page_obj = Paginator(notifications, 20).get_page(request.GET.get("page"))
    return render(request, "credit/proprietaire/abonnement_notifications.html", {
        "proprietaire": proprietaire,
        "page_obj": page_obj,
        "nombre_non_lues": notifications.filter(lue_le__isnull=True).count(),
        "ecritures_autorisees": ecriture_metier_autorisee(proprietaire),
    })


@never_cache
@login_required(login_url="credit:connexion")
@require_POST
@csrf_protect
def proprietaire_notification_lire(request, pk):
    proprietaire = _proprietaire_de_la_requete(request)
    notification = get_object_or_404(
        NotificationAbonnement.objects.filter(
            transaction__proprietaire=proprietaire),
        pk=pk,
    )
    # Mise a jour conditionnelle : ne pas changer la date des lectures precedentes.
    NotificationAbonnement.objects.filter(
        pk=notification.pk,
        transaction__proprietaire=proprietaire,
        lue_le__isnull=True,
    ).update(lue_le=timezone.now())
    return redirect("proprietaire_abonnement:notifications")
