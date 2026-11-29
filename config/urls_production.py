from django.urls import include, path

from config.urls import handler403, urlpatterns as routes_creditpro

urlpatterns = [
    path("liaison/nafore/oidc/", include("oauth2_provider.urls", namespace="oauth2_provider")),
    *routes_creditpro,
]
