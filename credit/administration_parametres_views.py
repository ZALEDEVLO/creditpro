from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods

from .administration_parametres_forms import (
    ParametresAbonnementsAdministrationForm,
    ParametresGenerauxAdministrationForm,
    ParametresNotificationsAdministrationForm,
)
from .administration_views import _controle_acces_administration
from .models import (
    ParametresAbonnement,
    ParametresPlateforme,
)


# ==================================================
# PARAMÈTRES GÉNÉRAUX DE LA PLATEFORME
# ==================================================
@never_cache
@require_http_methods(["GET", "POST"])
@csrf_protect
def parametres_general_administration(request):
    reponse = _controle_acces_administration(request)

    if reponse is not None:
        return reponse

    formulaire_valide = False
    texte_message = ""

    if request.method == "POST":
        with transaction.atomic():
            parametres = get_object_or_404(
                ParametresPlateforme.objects.select_for_update(),
                pk=1,
            )

            form = ParametresGenerauxAdministrationForm(
                request.POST,
                instance=parametres,
            )

            formulaire_valide = form.is_valid()

            if formulaire_valide:
                if form.has_changed():
                    parametres = form.save(commit=False)
                    parametres.modifie_par = request.user

                    parametres.save(
                        update_fields=[
                            "nom_plateforme",
                            "organisation",
                            "email_contact",
                            "couleur_principale",
                            "modifie_par",
                            "modifie_le",
                        ],
                    )

                    texte_message = (
                        "Les paramètres généraux ont été enregistrés."
                    )
                else:
                    texte_message = (
                        "Aucune modification à enregistrer."
                    )

        if formulaire_valide:
            messages.success(
                request,
                texte_message,
            )

            return redirect(
                "administration:parametres_general",
            )

    else:
        parametres = get_object_or_404(
            ParametresPlateforme,
            pk=1,
        )

        form = ParametresGenerauxAdministrationForm(
            instance=parametres,
        )

    return render(
        request,
        "credit/administration/parametres/general.html",
        {
            "administrateur": request.user,
            "page_active": "parametres",
            "onglet_actif": "general",
            "parametres": parametres,
            "form": form,
            "langue_configuration": settings.LANGUAGE_CODE,
            "devise_configuration": "FCFA (XOF)",
            "fuseau_horaire_configuration": settings.TIME_ZONE,
        },
    )


# ==================================================
# PARAMÈTRES DES NOTIFICATIONS ADMINISTRATIVES
# ==================================================
@never_cache
@require_http_methods(["GET", "POST"])
@csrf_protect
def parametres_notifications_administration(request):
    reponse = _controle_acces_administration(request)

    if reponse is not None:
        return reponse

    formulaire_valide = False
    texte_message = ""

    if request.method == "POST":
        with transaction.atomic():
            parametres = get_object_or_404(
                ParametresPlateforme.objects.select_for_update(),
                pk=1,
            )

            form = ParametresNotificationsAdministrationForm(
                request.POST,
                instance=parametres,
            )

            formulaire_valide = form.is_valid()

            if formulaire_valide:
                if form.has_changed():
                    parametres = form.save(commit=False)
                    parametres.modifie_par = request.user

                    parametres.save(
                        update_fields=[
                            *form.Meta.fields,
                            "modifie_par",
                            "modifie_le",
                        ],
                    )

                    texte_message = (
                        "Les préférences de notifications "
                        "et les choix des événements ont été enregistrés."
                    )
                else:
                    texte_message = (
                        "Aucune modification à enregistrer."
                    )

        if formulaire_valide:
            messages.success(
                request,
                texte_message,
            )

            return redirect(
                "administration:parametres_notifications",
            )

    else:
        parametres = get_object_or_404(
            ParametresPlateforme,
            pk=1,
        )

        form = ParametresNotificationsAdministrationForm(
            instance=parametres,
        )

    return render(
        request,
        "credit/administration/parametres/notifications.html",
        {
            "administrateur": request.user,
            "page_active": "parametres",
            "onglet_actif": "notifications",
            "parametres": parametres,
            "form": form,
            "evenements_notifications": form.evenements,
        },
    )


# ==================================================
# PARAMÈTRES DES ABONNEMENTS
# ==================================================
@never_cache
@require_http_methods(["GET", "POST"])
@csrf_protect
def parametres_abonnements_administration(request):
    reponse = _controle_acces_administration(request)

    if reponse is not None:
        return reponse

    formulaire_valide = False
    texte_message = ""

    if request.method == "POST":
        with transaction.atomic():
            parametres = get_object_or_404(
                ParametresAbonnement.objects.select_for_update(),
                pk=1,
            )

            form = ParametresAbonnementsAdministrationForm(
                request.POST,
                instance=parametres,
            )

            formulaire_valide = form.is_valid()

            if formulaire_valide:
                if form.has_changed():
                    parametres = form.save(commit=False)
                    parametres.modifie_par = request.user

                    parametres.save(
                        update_fields=[
                            *form.Meta.fields,
                            "modifie_par",
                            "modifie_le",
                        ],
                    )

                    texte_message = (
                        "Les paramètres des abonnements "
                        "ont été enregistrés."
                    )
                else:
                    texte_message = (
                        "Aucune modification à enregistrer."
                    )

        if formulaire_valide:
            messages.success(
                request,
                texte_message,
            )

            return redirect(
                "administration:parametres_abonnements",
            )

    else:
        parametres = get_object_or_404(
            ParametresAbonnement,
            pk=1,
        )

        form = ParametresAbonnementsAdministrationForm(
            instance=parametres,
        )

    return render(
        request,
        "credit/administration/parametres/abonnements.html",
        {
            "administrateur": request.user,
            "page_active": "parametres",
            "onglet_actif": "abonnements",
            "parametres": parametres,
            "form": form,
        },
    )