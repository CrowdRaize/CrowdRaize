"""The refresh-token cookie for web clients (module rule 8). Mobile clients get the token in the response body."""

from django.conf import settings
from rest_framework.response import Response

REFRESH_COOKIE = "cr_refresh"
REFRESH_COOKIE_PATH = "/api/v1/auth"


def set_refresh_cookie(response: Response, raw_token: str) -> None:
    response.set_cookie(
        REFRESH_COOKIE,
        raw_token,
        max_age=int(settings.AUTH_REFRESH_TTL_DAYS) * 24 * 3600,
        path=REFRESH_COOKIE_PATH,
        secure=bool(settings.AUTH_COOKIE_SECURE),
        httponly=True,
        samesite="Strict",
    )


def clear_refresh_cookie(response: Response) -> None:
    response.set_cookie(
        REFRESH_COOKIE,
        "",
        max_age=0,
        expires="Thu, 01 Jan 1970 00:00:00 GMT",
        path=REFRESH_COOKIE_PATH,
        secure=bool(settings.AUTH_COOKIE_SECURE),
        httponly=True,
        samesite="Strict",
    )
