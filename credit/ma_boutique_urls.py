from django.urls import path

from .ma_boutique_views import preparation

app_name = "ma_boutique"
urlpatterns = [path("", preparation, name="preparation")]
