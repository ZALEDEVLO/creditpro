from io import BytesIO
import logging

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Q
from PIL import Image, ImageOps

from .models import Proprietaire
from .proprietaire_images import (
    TAILLE_MAX_IMAGE,
    valider_image_proprietaire,
)
from .proprietaire_services import (
    _proprietaire_profil_verrouille,
)


logger = logging.getLogger(__name__)

CHAMPS_IMAGES_AUTORISES = {"photo", "logo"}


def _supprimer_fichier(stockage, nom):
    """Supprime un fichier et journalise un éventuel échec."""

    if not nom:
        return

    try:
        stockage.delete(nom)
    except Exception:
        logger.exception(
            "Impossible de supprimer un fichier d'image propriétaire."
        )


def _supprimer_ancien_fichier(stockage, nom):
    """Ne supprime pas un fichier encore référencé par un profil."""

    if not nom:
        return

    utilise = Proprietaire.objects.filter(
        Q(photo=nom) | Q(logo=nom),
    ).exists()

    if not utilise:
        _supprimer_fichier(stockage, nom)


def _reencoder_image(fichier):
    """Crée une image canonique sans reprendre les métadonnées."""

    valider_image_proprietaire(fichier)

    fichier.open("rb")
    position = fichier.tell()

    try:
        fichier.seek(0)
        contenu = fichier.read(TAILLE_MAX_IMAGE + 1)
    finally:
        fichier.seek(position)

    sortie = BytesIO()

    with Image.open(BytesIO(contenu)) as source:
        format_source = source.format
        source.load()

        orientee = ImageOps.exif_transpose(source)

        try:
            if format_source == "JPEG":
                mode = "RGB"
                format_sortie = "JPEG"
                nom = "image.jpg"
            else:
                mode = "RGBA"
                format_sortie = "PNG"
                nom = "image.png"

            convertie = orientee.convert(mode)

            try:
                propre = Image.new(
                    mode,
                    convertie.size,
                )

                try:
                    propre.paste(convertie)

                    if format_sortie == "JPEG":
                        propre.save(
                            sortie,
                            format="JPEG",
                            quality=90,
                        )
                    else:
                        propre.save(
                            sortie,
                            format="PNG",
                        )
                finally:
                    propre.close()
            finally:
                convertie.close()
        finally:
            if orientee is not source:
                orientee.close()

    contenu_propre = sortie.getvalue()

    if len(contenu_propre) > TAILLE_MAX_IMAGE:
        raise ValidationError(
            "L’image réencodée dépasse 2 Mo. "
            "Utilisez une image plus petite."
        )

    return ContentFile(
        contenu_propre,
        name=nom,
    )


def modifier_image_proprietaire(
    *,
    request,
    type_image,
    fichier=None,
    supprimer=False,
):
    """Enregistre, remplace ou supprime la photo ou le logo.

    Le propriétaire est choisi à partir de la requête.

    Le service doit ouvrir sa propre transaction principale :
    il ne doit pas être appelé depuis une autre transaction
    applicative.

    Les anciens fichiers sont supprimés après commit.
    """

    if type_image not in CHAMPS_IMAGES_AUTORISES:
        raise ValidationError(
            "Le type d’image demandé n’est pas autorisé."
        )

    if not isinstance(supprimer, bool):
        raise ValidationError(
            "La demande de suppression est invalide."
        )

    if fichier is not None and supprimer:
        raise ValidationError(
            "Choisissez soit une nouvelle image, "
            "soit la suppression de l’image actuelle."
        )

    if fichier is None and not supprimer:
        raise ValidationError(
            "Sélectionnez une image ou demandez sa suppression."
        )

    nouveau_nom = None
    stockage = None

    try:
        with transaction.atomic(durable=True):
            proprietaire = _proprietaire_profil_verrouille(
                request,
            )

            champ = getattr(proprietaire, type_image)
            stockage = champ.storage
            ancien_nom = champ.name

            if supprimer:
                setattr(
                    proprietaire,
                    type_image,
                    "",
                )
            else:
                image_propre = _reencoder_image(fichier)

                try:
                    champ.save(
                        image_propre.name,
                        image_propre,
                        save=False,
                    )
                    nouveau_nom = champ.name
                finally:
                    image_propre.close()

            proprietaire.save(
                update_fields=[
                    type_image,
                    "modifie_le",
                ],
            )

            if ancien_nom and ancien_nom != nouveau_nom:
                transaction.on_commit(
                    lambda: _supprimer_ancien_fichier(
                        stockage,
                        ancien_nom,
                    ),
                    robust=True,
                )

            return proprietaire

    except Exception:
        if nouveau_nom and stockage is not None:
            _supprimer_fichier(
                stockage,
                nouveau_nom,
            )
        raise