from django.urls import path
from .public_views import accueil_public
from .planification_views import prevision_creer, prevision_action, prevision_mouvement
from .echeance_views import echeance_modifier
from .dette_fournisseur_comptabilisation_views import dette_fournisseur_comptabiliser
from .dette_comptabilisation_views import dette_comptabiliser

from .juridique_views import (
    document_juridique,
    informations_publiques,
)

from .client_views import (
    client_creer,
    client_desactiver,
    client_detail,
    client_liste,
    client_modifier,
    client_suggestions,
)
from .dette_fournisseur_views import (
    dette_fournisseur_creer,
    dette_fournisseur_detail,
    dette_fournisseur_liste,
    dette_fournisseur_word,
)
from .dette_views import (
    dette_creer,
    dette_detail,
    dette_liste,
    dette_telecharger_word,
)
from .fournisseur_views import (
    fournisseur_creer,
    fournisseur_desactiver,
    fournisseur_detail,
    fournisseur_liste,
    fournisseur_modifier,
    fournisseur_suggestions,
)
from .justificatif_fournisseur_views import (
    justificatif_fournisseur_liste,
)
from .paiement_views import (
    paiement_annuler,
    paiement_creer,
    paiement_detail,
    paiement_liste,
)
from .proprietaire_views import (
    proprietaire_accueil,
    proprietaire_entreprise,
    proprietaire_profil,
)
from .recu_views import (
    recu_liste,
    recu_telecharger_word,
)
from .reglement_fournisseur_views import (
    reglement_fournisseur_annuler,
    reglement_fournisseur_creer,
    reglement_fournisseur_detail,
    reglement_fournisseur_liste,
    reglement_fournisseur_word,
)
from .views import (
    ConnexionProprietaireView,
    DeconnexionProprietaireView,
    inscription,
    renvoyer_code_email,
    tableau_de_bord,
    verification_email,
)


app_name = "credit"


urlpatterns = [
    # ==================================================
    # ACCUEIL PUBLIC ET TABLEAU DE BORD
    # ==================================================
    path(
        "",
        accueil_public,
        name="accueil_public",
    ),
    path(
        "tableau-de-bord/",
        tableau_de_bord,
        name="tableau_de_bord",
    ),
    # ==================================================
    # MON ESPACE
    # ==================================================
    path(
        "mon-espace/",
        proprietaire_accueil,
        name="proprietaire_accueil",
    ),
    path(
        "mon-espace/profil/",
        proprietaire_profil,
        name="proprietaire_profil",
    ),
    path(
        "mon-espace/entreprise/",
        proprietaire_entreprise,
        name="proprietaire_entreprise",
    ),

    # ==================================================
    # CONNEXION ET DÉCONNEXION
    # ==================================================
    path(
        "connexion/",
        ConnexionProprietaireView.as_view(),
        name="connexion",
    ),
    path(
        "deconnexion/",
        DeconnexionProprietaireView.as_view(),
        name="deconnexion",
    ),

    # ==================================================
    # INSCRIPTION ET VÉRIFICATION EMAIL
    # ==================================================
    path(
        "inscription/",
        inscription,
        name="inscription",
    ),
    path(
        "verification-email/",
        verification_email,
        name="verification_email",
    ),
    path(
        "verification-email/renvoyer/",
        renvoyer_code_email,
        name="renvoyer_code_email",
    ),

    # ==================================================
    # CLIENTS
    # ==================================================
    path(
        "clients/",
        client_liste,
        name="client_liste",
    ),
    path(
        "clients/ajouter/",
        client_creer,
        name="client_creer",
    ),
    path(
        "clients/suggestions/",
        client_suggestions,
        name="client_suggestions",
    ),
    path(
        "clients/<int:pk>/",
        client_detail,
        name="client_detail",
    ),
    path(
        "clients/<int:pk>/modifier/",
        client_modifier,
        name="client_modifier",
    ),
    path(
        "clients/<int:pk>/desactiver/",
        client_desactiver,
        name="client_desactiver",
    ),

    # ==================================================
    # DETTES CLIENTS
    # ==================================================
    path(
        "dettes/",
        dette_liste,
        name="dette_liste",
    ),
    path(
        "dettes/ajouter/",
        dette_creer,
        name="dette_creer",
    ),
    path(
        "dettes/<int:pk>/",
        dette_detail,
        name="dette_detail",
    ),
    path(
        "dettes/<int:pk>/telecharger-word/",
        dette_telecharger_word,
        name="dette_telecharger_word",
    ),

    # ==================================================
    # ENCAISSEMENTS CLIENTS
    # ==================================================
    path(
        "encaissements/",
        paiement_liste,
        name="paiement_liste",
    ),
    path(
        "encaissements/ajouter/",
        paiement_creer,
        name="paiement_creer",
    ),
    path(
        "encaissements/<int:pk>/",
        paiement_detail,
        name="paiement_detail",
    ),
    path(
        "encaissements/<int:pk>/annuler/",
        paiement_annuler,
        name="paiement_annuler",
    ),

    # ==================================================
    # REÇUS CLIENTS
    # ==================================================
    path(
        "recus-clients/",
        recu_liste,
        name="recu_liste",
    ),
    path(
        "recus-clients/<int:pk>/telecharger-word/",
        recu_telecharger_word,
        name="recu_telecharger_word",
    ),

    # ==================================================
    # FICHES FOURNISSEURS
    # ==================================================
    path(
        "fournisseurs/",
        fournisseur_liste,
        name="fournisseur_liste",
    ),
    path(
        "fournisseurs/ajouter/",
        fournisseur_creer,
        name="fournisseur_creer",
    ),
    path(
        "fournisseurs/suggestions/",
        fournisseur_suggestions,
        name="fournisseur_suggestions",
    ),
    path(
        "fournisseurs/<int:pk>/",
        fournisseur_detail,
        name="fournisseur_detail",
    ),
    path(
        "fournisseurs/<int:pk>/modifier/",
        fournisseur_modifier,
        name="fournisseur_modifier",
    ),
    path(
        "fournisseurs/<int:pk>/desactiver/",
        fournisseur_desactiver,
        name="fournisseur_desactiver",
    ),

    # ==================================================
    # DETTES FOURNISSEURS
    # ==================================================
    path(
        "dettes-fournisseurs/",
        dette_fournisseur_liste,
        name="dette_fournisseur_liste",
    ),
    path(
        "dettes-fournisseurs/ajouter/",
        dette_fournisseur_creer,
        name="dette_fournisseur_creer",
    ),
    path(
        "dettes-fournisseurs/<int:pk>/",
        dette_fournisseur_detail,
        name="dette_fournisseur_detail",
    ),
    path(
        "dettes-fournisseurs/<int:pk>/telecharger-word/",
        dette_fournisseur_word,
        name="dette_fournisseur_word",
    ),

    # ==================================================
    # RÈGLEMENTS FOURNISSEURS
    # ==================================================
    path(
        "reglements-fournisseurs/",
        reglement_fournisseur_liste,
        name="reglement_fournisseur_liste",
    ),
    path(
        "reglements-fournisseurs/ajouter/",
        reglement_fournisseur_creer,
        name="reglement_fournisseur_creer",
    ),
    path(
        "reglements-fournisseurs/<int:pk>/",
        reglement_fournisseur_detail,
        name="reglement_fournisseur_detail",
    ),
    path(
        "reglements-fournisseurs/<int:pk>/annuler/",
        reglement_fournisseur_annuler,
        name="reglement_fournisseur_annuler",
    ),
    path(
        "reglements-fournisseurs/<int:pk>/telecharger-word/",
        reglement_fournisseur_word,
        name="reglement_fournisseur_word",
    ),

    # ==================================================
    # JUSTIFICATIFS FOURNISSEURS
    # ==================================================
    path(
        "justificatifs-fournisseurs/",
        justificatif_fournisseur_liste,
        name="justificatif_fournisseur_liste",
    ),
]

urlpatterns += [
    path("dettes/<int:pk>/comptabiliser/", dette_comptabiliser, name="dette_comptabiliser"),
]

urlpatterns += [
    path(
        "dettes-fournisseurs/<int:pk>/comptabiliser/",
        dette_fournisseur_comptabiliser,
        name="dette_fournisseur_comptabiliser",
    ),
]

urlpatterns += [
    path("dettes/<int:pk>/echeance/", echeance_modifier, {"circuit": "client"}, name="dette_echeance_modifier"),
    path("dettes-fournisseurs/<int:pk>/echeance/", echeance_modifier, {"circuit": "fournisseur"}, name="dette_fournisseur_echeance_modifier"),
]

urlpatterns += [
    path("planification/<str:circuit>/dettes/<int:dette_pk>/ajouter/", prevision_creer, name="prevision_creer"),
    path("planification/<int:pk>/modifier/", prevision_action, {"action": "modifier"}, name="prevision_modifier"),
    path("planification/<int:pk>/reporter/", prevision_action, {"action": "reporter"}, name="prevision_reporter"),
    path("planification/<int:pk>/annuler/", prevision_action, {"action": "annuler"}, name="prevision_annuler"),
    path("planification/<int:pk>/enregistrer/", prevision_mouvement, name="prevision_mouvement"),
]

urlpatterns += [
    path(
        "informations/",
        informations_publiques,
        name="informations_publiques",
    ),
    path(
        "informations/<slug:document>/",
        document_juridique,
        name="document_juridique",
    ),
]
