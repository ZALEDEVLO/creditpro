from io import BytesIO
from pathlib import PurePosixPath
import uuid
import warnings

from django.core.exceptions import ValidationError
from PIL import Image, UnidentifiedImageError


TAILLE_MAX_IMAGE = 2 * 1024 * 1024
DIMENSION_MAX_IMAGE = 4096
FORMATS_IMAGES = {"JPEG", "PNG"}


def chemin_image_proprietaire(instance, filename):
    """Génère un nom sans reprendre le chemin fourni par l'utilisateur."""

    extension = PurePosixPath(
        filename.replace("\\", "/")
    ).suffix.lower()

    if extension not in {".jpg", ".jpeg", ".png"}:
        extension = ".img"

    return (
        f"proprietaires/{instance.pk}/"
        f"{uuid.uuid4().hex}{extension}"
    )


def valider_image_proprietaire(fichier):
    """Valide le poids, le format réel, les dimensions et le décodage."""

    if not fichier:
        return

    if fichier.size > TAILLE_MAX_IMAGE:
        raise ValidationError(
            "L’image ne doit pas dépasser 2 Mo."
        )

    fichier.open("rb")
    position = fichier.tell()

    try:
        fichier.seek(0)
        contenu = fichier.read(TAILLE_MAX_IMAGE + 1)
    finally:
        fichier.seek(position)

    if len(contenu) > TAILLE_MAX_IMAGE:
        raise ValidationError(
            "L’image ne doit pas dépasser 2 Mo."
        )

    try:
        with warnings.catch_warnings():
            warnings.simplefilter(
                "error",
                Image.DecompressionBombWarning,
            )

            with Image.open(BytesIO(contenu)) as image:
                if image.format not in FORMATS_IMAGES:
                    raise ValidationError(
                        "Utilisez une image JPEG ou PNG."
                    )

                if max(image.size) > DIMENSION_MAX_IMAGE:
                    raise ValidationError(
                        "Chaque dimension doit être inférieure "
                        "ou égale à 4096 pixels."
                    )

                if getattr(image, "n_frames", 1) != 1:
                    raise ValidationError(
                        "Les images animées ne sont pas acceptées."
                    )

                image.verify()

            with Image.open(BytesIO(contenu)) as image:
                image.load()

    except (
        UnidentifiedImageError,
        OSError,
        ValueError,
        SyntaxError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ) as exc:
        raise ValidationError(
            "Le fichier n’est pas une image valide."
        ) from exc