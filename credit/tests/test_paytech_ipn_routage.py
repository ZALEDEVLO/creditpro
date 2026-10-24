"""Route IPN publique : resolution et desactivation sans API ni base."""
from django.test import SimpleTestCase, override_settings
from django.urls import resolve, reverse

from credit.paytech_ipn_views import paytech_ipn


class RouteIPNPayTechTests(SimpleTestCase):
    def test_route_raccordee_au_bon_controleur(self):
        url = reverse("proprietaire_abonnement:paytech_ipn")
        self.assertEqual(resolve(url).func, paytech_ipn)

    @override_settings(PAYTECH_IPN_ENABLED=False)
    def test_route_desactivee_sans_base_ni_api(self):
        url = reverse("proprietaire_abonnement:paytech_ipn")
        reponse = self.client.post(url, data="{}", content_type="application/json")
        self.assertEqual(reponse.status_code, 503)
        self.assertEqual(reponse.json().get("code"), "reception_desactivee")
