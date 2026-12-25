"""DRF throttles on the Redis cache (PLAT-F10). Views opt in with `throttle_classes = [AuthIPThrottle, ...]`.

Rates are read from settings (environment) on every request, e.g. `THROTTLE_AUTH_IP=10/min`.
"""

from typing import TYPE_CHECKING, Any

import redis
import structlog
from django.conf import settings
from rest_framework.request import Request
from rest_framework.throttling import SimpleRateThrottle

if TYPE_CHECKING:  # importing APIView here would be circular: DRF reads DEFAULT_THROTTLE_CLASSES while defining it
    from rest_framework.views import APIView

logger = structlog.get_logger(__name__)


def client_ip(request: Request | Any) -> str:
    """The caller's address. `X-Forwarded-For` counts only behind `TRUSTED_PROXY_COUNT` proxies.

    Each trusted proxy appends the address it received the request from, so with N proxies the real client is the
    entry at index `-N`; everything to its left may have been forged by the client.
    """
    remote = str(request.META.get("REMOTE_ADDR", ""))
    trusted = int(settings.TRUSTED_PROXY_COUNT)
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if trusted >= 1 and forwarded:
        entries = [entry.strip() for entry in forwarded.split(",") if entry.strip()]
        if len(entries) >= trusted:
            return str(entries[-trusted])
    return remote


def _user_or_ip(request: Request) -> str:
    user = request.user
    if user is not None and user.is_authenticated:
        return f"user:{user.pk}"
    return f"ip:{client_ip(request)}"


class _Throttle(SimpleRateThrottle):
    rate_setting: str

    def get_rate(self) -> str:
        return str(getattr(settings, self.rate_setting))

    def identify(self, request: Request) -> str:
        raise NotImplementedError

    def get_cache_key(self, request: Request, view: "APIView") -> str | None:
        return self.cache_format % {"scope": self.scope, "ident": self.identify(request)}

    def allow_request(self, request: Request, view: "APIView") -> bool:
        try:
            return super().allow_request(request, view)
        except (redis.RedisError, OSError):
            # The limiter is a safety net, not a dependency: with Redis down requests go through.
            logger.warning("throttle.unavailable", scope=self.scope)
            return True


class AuthIPThrottle(_Throttle):
    scope = "auth_ip"
    rate_setting = "THROTTLE_AUTH_IP"

    def identify(self, request: Request) -> str:
        return f"ip:{client_ip(request)}"


class RefreshIPThrottle(_Throttle):
    """Token refresh runs on every full page load (SessionGate), so it gets its own, looser budget."""

    scope = "refresh_ip"
    rate_setting = "THROTTLE_REFRESH_IP"

    def identify(self, request: Request) -> str:
        return f"ip:{client_ip(request)}"


class AIUserThrottle(_Throttle):
    scope = "ai_user"
    rate_setting = "THROTTLE_AI_USER"

    def identify(self, request: Request) -> str:
        return _user_or_ip(request)


class UploadUserThrottle(_Throttle):
    scope = "upload_user"
    rate_setting = "THROTTLE_UPLOAD_USER"

    def identify(self, request: Request) -> str:
        return _user_or_ip(request)


class PaymentUserThrottle(_Throttle):
    scope = "payment_user"
    rate_setting = "THROTTLE_PAYMENT_USER"

    def identify(self, request: Request) -> str:
        return _user_or_ip(request)


class WebhookIPThrottle(_Throttle):
    scope = "webhook_ip"
    rate_setting = "THROTTLE_WEBHOOK_IP"

    def identify(self, request: Request) -> str:
        return f"ip:{client_ip(request)}"


class PaymentWebhookIPThrottle(_Throttle):
    """FUND-F05: the payment provider's webhook, 600/min per IP (busier than the other webhooks)."""

    scope = "payment_webhook_ip"
    rate_setting = "THROTTLE_PAYMENT_WEBHOOK_IP"

    def identify(self, request: Request) -> str:
        return f"ip:{client_ip(request)}"


class GlobalUserThrottle(_Throttle):
    scope = "global"
    rate_setting = "THROTTLE_GLOBAL"

    def identify(self, request: Request) -> str:
        return _user_or_ip(request)
