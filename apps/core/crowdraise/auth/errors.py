"""Authentication failures with codes of their own. The API error handler keeps their `code` (all answer 401)."""

from rest_framework.exceptions import AuthenticationFailed


class TokenExpired(AuthenticationFailed):
    """The access token's `exp` has passed; the client should refresh it."""

    default_detail = "Your access token has expired."
    default_code = "token_expired"


class TokenRevoked(AuthenticationFailed):
    """The access token predates the user's `token_version` (logout-all, password change, suspension)."""

    default_detail = "Your session has ended. Sign in again."
    default_code = "token_revoked"
