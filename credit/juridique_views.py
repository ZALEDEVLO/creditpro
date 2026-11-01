"""Informations publiques et documents juridiques préparatoires."""

from django.http import Http404
from django.shortcuts import render
from django.views.decorators.http import require_safe


DOCUMENTS = {
    "mentions-legales": {
        "titre": "Mentions légales",
        "statut": "Version préparatoire — informations à compléter",
        "sections": [
            (
                "Exploitant",
                [
                    "CréditPro est exploité par MAMADOU SALIOU SOW, "
                    "entreprise individuelle.",
                    "Adresse : Dakar, Castors, rue A, Sénégal.",
                    "E-mail : creditprogestion@gmail.com.",
                    "Téléphone : +221 78 117 68 83.",
                    "Les références d’immatriculation restent à compléter.",
                ],
            ),
            (
                "Hébergement",
                [
                    "L’application est hébergée sur PythonAnywhere.",
                    "La raison sociale et les coordonnées complètes "
                    "de l’hébergeur restent à vérifier et à compléter.",
                ],
            ),
            (
                "Présentation du service",
                [
                    "CréditPro permet de suivre les clients, fournisseurs, "
                    "dettes, règlements et échéances d’une activité.",
                    "Le service présenté est un outil de gestion, "
                    "et non une offre de prêt ou de financement.",
                ],
            ),
        ],
    },
    "cgu": {
        "titre": "Conditions générales d’utilisation",
        "statut": "Version préparatoire — non soumise à acceptation",
        "sections": [
            (
                "Objet du service",
                [
                    "CréditPro permet d’enregistrer et de suivre les "
                    "clients, fournisseurs, dettes, encaissements, "
                    "règlements et versements prévus.",
                    "Une opération enregistrée dans l’application "
                    "ne prouve pas, à elle seule, un transfert d’argent "
                    "et ne déclenche pas un paiement en ligne.",
                ],
            ),
            (
                "Compte et accès",
                [
                    "L’inscription comprend une vérification "
                    "de l’adresse e-mail.",
                    "Les fonctionnalités accessibles dépendent "
                    "des droits du compte et de l’état de l’abonnement.",
                ],
            ),
            (
                "Utilisation du compte",
                [
                    "Le projet de conditions prévoit que l’utilisateur "
                    "protège ses identifiants et vérifie les informations "
                    "qu’il enregistre.",
                    "Les règles de suspension, de fermeture du compte, "
                    "de responsabilité et de règlement des différends "
                    "restent à finaliser.",
                ],
            ),
        ],
    },
    "abonnements": {
        "titre": "Conditions d’abonnement",
        "statut": "Version préparatoire — conditions commerciales à finaliser",
        "sections": [
            (
                "Objet de l’abonnement",
                [
                    "L’abonnement concerne l’accès aux fonctionnalités "
                    "de CréditPro selon l’offre choisie.",
                    "Le paiement d’un abonnement est distinct "
                    "des encaissements et règlements enregistrés "
                    "par l’utilisateur pour son activité.",
                ],
            ),
            (
                "Offres et durée d’accès",
                [
                    "Les prix, les fonctionnalités incluses, les durées "
                    "d’accès et les éventuelles conditions d’essai "
                    "devront être précisés avant toute commande.",
                    "Les conditions d’expiration, de résiliation "
                    "et de récupération des données restent à finaliser.",
                ],
            ),
            (
                "Renouvellement",
                [
                    "Le renouvellement avec débit automatique "
                    "est envisagé, mais sa disponibilité "
                    "n’est pas confirmée.",
                    "La création d’un compte n’autorise "
                    "aucun débit récurrent.",
                    "Les modalités d’autorisation et d’arrêt "
                    "du renouvellement devront être précisées "
                    "avant son activation.",
                ],
            ),
        ],
    },
    "remboursements": {
        "titre": "Politique de remboursement",
        "statut": "Version préparatoire — à définir avant ouverture des paiements",
        "sections": [
            (
                "Conditions à finaliser",
                [
                    "Les conditions et délais de remboursement "
                    "ne sont pas encore définis.",
                    "La version définitive précisera notamment "
                    "le traitement des doubles paiements, des débits "
                    "sans attribution d’accès et des erreurs de paiement.",
                    "Ce projet ne prévoit ni exclusion générale "
                    "de remboursement ni garantie de remboursement.",
                ],
            ),
            (
                "Nous contacter",
                [
                    "Pour toute question, contactez "
                    "creditprogestion@gmail.com.",
                    "Ne communiquez jamais votre mot de passe, "
                    "vos codes de validation ou vos identifiants "
                    "de paiement.",
                ],
            ),
        ],
    },
    "confidentialite": {
        "titre": "Informations sur la confidentialité",
        "statut": "Version préparatoire — informations à compléter",
        "sections": [
            (
                "Responsable et contact",
                [
                    "CréditPro est exploité par MAMADOU SALIOU SOW, "
                    "à Dakar, Castors, rue A, Sénégal.",
                    "Contact : creditprogestion@gmail.com.",
                ],
            ),
            (
                "Données concernées",
                [
                    "Les données du compte comprennent notamment "
                    "le nom d’utilisateur, le nom, le téléphone, "
                    "l’adresse e-mail et le mot de passe "
                    "renseignés à l’inscription.",
                    "L’utilisateur peut également renseigner "
                    "des informations professionnelles et enregistrer "
                    "des données sur ses clients, fournisseurs "
                    "et opérations de gestion.",
                ],
            ),
            (
                "Utilisation des données",
                [
                    "Les usages identifiés concernent la gestion "
                    "du compte, la vérification de l’adresse e-mail "
                    "et le fonctionnement des outils de gestion.",
                    "Les finalités détaillées, les fondements "
                    "applicables et les destinataires restent "
                    "à compléter dans la version définitive.",
                ],
            ),
            (
                "Prestataires et sauvegardes",
                [
                    "Des prestataires techniques interviennent "
                    "pour l’hébergement et l’envoi des e-mails "
                    "nécessaires au fonctionnement du compte.",
                    "Selon les informations de l’exploitant, "
                    "les sauvegardes de la base de données "
                    "et des fichiers privés sont conservées "
                    "sur l’hébergement.",
                    "Leur fréquence, leur durée de conservation "
                    "et les lieux de traitement des données "
                    "restent à vérifier.",
                ],
            ),
            (
                "Cookies et suivi",
                [
                    "Aucun outil publicitaire ou de mesure d’audience "
                    "externe n’a été déclaré par l’exploitant.",
                    "L’inventaire des cookies et autres traceurs "
                    "techniques reste à vérifier.",
                ],
            ),
            (
                "Conservation et droits",
                [
                    "Les durées de conservation des données "
                    "et les modalités d’exercice des droits "
                    "restent à préciser.",
                    "Pour toute question concernant vos données, "
                    "contactez creditprogestion@gmail.com.",
                    "Cette page ne demande pas de consentement global "
                    "à tous les traitements de données.",
                ],
            ),
        ],
    },
}


@require_safe
def document_juridique(request, document):
    contenu = DOCUMENTS.get(document)

    if contenu is None:
        raise Http404("Document introuvable.")

    return render(
        request,
        "credit/public/document_juridique.html",
        {
            "document": contenu,
            "documents": DOCUMENTS,
            "document_slug": document,
        },
    )


@require_safe
def informations_publiques(request):
    return render(
        request,
        "credit/public/informations.html",
    )
