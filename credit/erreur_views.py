from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.cache import never_cache


MESSAGE_ABONNEMENT = (
    "Les écritures métier sont indisponibles pour cet espace. "
    "Un compte propriétaire actif, un e-mail vérifié "
    "et une période d'abonnement en cours "
    "ou en grâce sont nécessaires."
)

MESSAGES_CONNEXION = {
    "Une connexion est obligatoire.",
    "Reconnectez-vous et validez le code reçu par email.",
    "Votre vérification n'est plus valable. Reconnectez-vous.",
}

MESSAGES_EMAIL = {
    "Votre adresse email doit être vérifiée.",
}

MESSAGES_ESPACE = {
    "Cet espace propriétaire est indisponible.",
    "Aucun espace propriétaire n'est associé à ce compte.",
    "Votre accès à cet espace est désactivé.",
}


@never_cache
def acces_refuse(request, exception):
    """Explique un refus d'accès sans exposer une exception inconnue.

    La réponse conserve le statut HTTP 403.
    Les contrôles des vues et des services restent inchangés.
    """

    motif = str(exception)

    contexte = {
        "titre_refus": "Cette opération n’est pas autorisée",
        "message_refus": (
            "Votre accès actuel ne permet pas d’effectuer "
            "cette opération."
        ),
        "information_refus": (
            "Si vous pensez qu’il s’agit d’une erreur, "
            "contactez l’administrateur de CréditPro."
        ),
        "url_action": reverse("credit:connexion"),
        "libelle_action": "Accéder à la connexion",
    }

    if motif == MESSAGE_ABONNEMENT:
        contexte.update(
            {
                "titre_refus": (
                    "Les écritures sont temporairement indisponibles"
                ),
                "message_refus": (
                    "Cette opération nécessite un compte propriétaire "
                    "actif, un email vérifié et un abonnement "
                    "en cours ou en période de grâce."
                ),
                "information_refus": (
                    "Si votre accès propriétaire est toujours valide, "
                    "vous pouvez continuer à consulter vos données "
                    "et votre historique. Contactez l’administrateur "
                    "pour vérifier ou renouveler votre abonnement."
                ),
                "url_action": reverse("credit:tableau_de_bord"),
                "libelle_action": "Retour au tableau de bord",
            }
        )

    elif motif in MESSAGES_CONNEXION:
        contexte.update(
            {
                "titre_refus": "Veuillez confirmer votre connexion",
                "message_refus": (
                    "Votre connexion doit être confirmée avant "
                    "de pouvoir accéder à cet espace."
                ),
                "information_refus": (
                    "Reconnectez-vous puis validez le code "
                    "reçu par email."
                ),
                "libelle_action": "Se reconnecter",
            }
        )

    elif motif in MESSAGES_EMAIL:
        contexte.update(
            {
                "titre_refus": "Votre email doit être vérifié",
                "message_refus": (
                    "Une adresse email vérifiée est nécessaire "
                    "pour accéder à cet espace."
                ),
                "information_refus": (
                    "Reprenez le parcours de connexion. "
                    "Si la vérification reste impossible, "
                    "contactez l’administrateur."
                ),
                "libelle_action": "Retour à la connexion",
            }
        )

    elif motif in MESSAGES_ESPACE:
        contexte.update(
            {
                "titre_refus": "Votre espace est indisponible",
                "message_refus": (
                    "Ce compte ne permet pas actuellement "
                    "d’accéder à un espace propriétaire actif."
                ),
                "information_refus": (
                    "Contactez l’administrateur pour vérifier "
                    "l’état de votre compte et de votre espace."
                ),
                "libelle_action": "Retour à la connexion",
            }
        )

    return render(
        request,
        "credit/erreurs/acces_refuse.html",
        contexte,
        status=403,
    )