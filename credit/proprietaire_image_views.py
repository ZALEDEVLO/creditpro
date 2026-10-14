from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import FileResponse, Http404
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_GET, require_POST

from .proprietaire_image_forms import ImageProprietaireForm
from .proprietaire_image_services import (
    modifier_image_proprietaire,
)
from .proprietaire_views import _ajouter_erreurs_service
from .views import _proprietaire_de_la_requete


TYPES_IMAGES = {
    "photo": "Photo du propriétaire",
    "logo": "Logo de l’entreprise",
}


def _type_image_autorise(type_image):
    if type_image not in TYPES_IMAGES:
        raise Http404(
            "Cette image n’existe pas."
        )


def _page_images(
    request,
    proprietaire,
    *,
    formulaire=None,
    type_image=None,
):
    cartes = []

    for type_carte, titre in TYPES_IMAGES.items():
        cartes.append(
            {
                "type": type_carte,
                "titre": titre,
                "image": getattr(
                    proprietaire,
                    type_carte,
                ),
                "form": (
                    formulaire
                    if type_carte == type_image
                    else ImageProprietaireForm(
                        prefix=type_carte,
                    )
                ),
            }
        )

    return render(
        request,
        "credit/proprietaire/images.html",
        {
            "proprietaire": proprietaire,
            "cartes_images": cartes,
        },
    )


@never_cache
@login_required(login_url="credit:connexion")
@require_GET
def proprietaire_images(request):
    """Affiche les formulaires de gestion de la photo et du logo."""

    proprietaire = _proprietaire_de_la_requete(
        request,
    )

    return _page_images(
        request,
        proprietaire,
    )


@never_cache
@login_required(login_url="credit:connexion")
@require_POST
@csrf_protect
def proprietaire_image_modifier(request, type_image):
    """Enregistre ou supprime une image du propriétaire connecté."""

    _type_image_autorise(type_image)

    proprietaire = _proprietaire_de_la_requete(
        request,
    )

    formulaire = ImageProprietaireForm(
        data=request.POST,
        files=request.FILES,
        prefix=type_image,
    )

    if formulaire.is_valid():
        try:
            modifier_image_proprietaire(
                request=request,
                type_image=type_image,
                fichier=formulaire.cleaned_data.get(
                    "fichier",
                ),
                supprimer=formulaire.cleaned_data[
                    "supprimer"
                ],
            )
        except ValidationError as erreur:
            _ajouter_erreurs_service(
                formulaire,
                erreur,
            )
        else:
            if formulaire.cleaned_data["supprimer"]:
                texte = (
                    "Votre photo a été supprimée."
                    if type_image == "photo"
                    else (
                        "Le logo de votre entreprise "
                        "a été supprimé."
                    )
                )
            else:
                texte = (
                    "Votre photo a été enregistrée."
                    if type_image == "photo"
                    else (
                        "Le logo de votre entreprise "
                        "a été enregistré."
                    )
                )

            messages.success(
                request,
                texte,
            )

            return redirect(
                "proprietaire_images:liste",
            )

    proprietaire.refresh_from_db()

    return _page_images(
        request,
        proprietaire,
        formulaire=formulaire,
        type_image=type_image,
    )


@never_cache
@login_required(login_url="credit:connexion")
@require_GET
def proprietaire_image_afficher(request, type_image):
    """Sert uniquement une image du propriétaire connecté."""

    _type_image_autorise(type_image)

    proprietaire = _proprietaire_de_la_requete(
        request,
    )

    champ = getattr(
        proprietaire,
        type_image,
    )

    if not champ.name:
        raise Http404(
            "Aucune image n’est enregistrée."
        )

    nom = champ.name.lower()

    if nom.endswith(".png"):
        content_type = "image/png"
        extension = "png"
    elif nom.endswith((".jpg", ".jpeg")):
        content_type = "image/jpeg"
        extension = "jpg"
    else:
        raise Http404(
            "Le format de cette image n’est pas disponible."
        )

    try:
        fichier = champ.storage.open(
            champ.name,
            "rb",
        )
    except FileNotFoundError:
        raise Http404(
            "Le fichier image est introuvable."
        ) from None

    response = FileResponse(
        fichier,
        content_type=content_type,
        as_attachment=False,
        filename=f"{type_image}.{extension}",
    )

    response["X-Content-Type-Options"] = "nosniff"

    return response