from django.urls import path
from .proprietaire_abonnement_views import proprietaire_abonnement
from .proprietaire_transaction_abonnement_views import proprietaire_abonnement_offres_live as proprietaire_abonnement_offres, proprietaire_transaction_preparer, proprietaire_transaction_detail, proprietaire_transaction_choisir_moyen, proprietaire_transaction_lancer_paiement, proprietaire_transaction_verifier, proprietaire_transaction_retour, proprietaire_transaction_annulation
from .proprietaire_notification_abonnement_views import proprietaire_notifications, proprietaire_notification_lire
from .paydunya_ipn_views import paydunya_ipn
app_name = 'proprietaire_abonnement'
urlpatterns = [path('', proprietaire_abonnement, name='detail'), path('offres/', proprietaire_abonnement_offres, name='offres'), path('notifications/', proprietaire_notifications, name='notifications'), path('notifications/<uuid:pk>/lire/', proprietaire_notification_lire, name='notification_lire'), path('transactions/preparer/', proprietaire_transaction_preparer, name='transaction_preparer'), path('transactions/<uuid:pk>/', proprietaire_transaction_detail, name='transaction_detail'), path('transactions/<uuid:pk>/moyen/', proprietaire_transaction_choisir_moyen, name='transaction_choisir_moyen'), path('transactions/<uuid:pk>/lancer/', proprietaire_transaction_lancer_paiement, name='transaction_lancer_paiement'), path('transactions/<uuid:pk>/verifier/', proprietaire_transaction_verifier, name='transaction_verifier'), path('transactions/<uuid:pk>/retour/', proprietaire_transaction_retour, name='transaction_retour'), path('transactions/<uuid:pk>/annulation/', proprietaire_transaction_annulation, name='transaction_annulation'), path('paydunya/ipn/', paydunya_ipn, name='paydunya_ipn')]
from django.urls import path as _path_reprise
from .proprietaire_transaction_abonnement_views import proprietaire_transaction_reessayer as _vue_reessayer
urlpatterns += [_path_reprise('transactions/<uuid:pk>/reessayer/', _vue_reessayer, name='transaction_reessayer')]
from .paytech_ipn_views import paytech_ipn
urlpatterns += [path('paytech/ipn/', paytech_ipn, name='paytech_ipn')]
PAYTECH_IPN_ROUTE_V1 = True

from .facturation_apercu_views import dossier_facturation_apercu
urlpatterns += [path("facturation/dossiers/<uuid:pk>/apercu/", dossier_facturation_apercu, name="dossier_facturation_apercu")]
