from oauth2_provider.oauth2_validators import OAuth2Validator


class ValidateurNafore(OAuth2Validator):
    def save_bearer_token(self, token, request, *args, **kwargs):
        # Pas de rafraichissement pour cette passerelle d'identification.
        token.pop("refresh_token", None)
        return super().save_bearer_token(token, request, *args, **kwargs)
