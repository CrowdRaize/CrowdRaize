"""Health checks, the public config endpoint and the /api/ fallbacks."""

from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import Any

import redis
import structlog
from django.conf import settings
from django.db import connection
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.views.defaults import page_not_found, server_error
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from crowdraise.platform import providers, public_config
from crowdraise.platform import settings as platform_settings
from crowdraise.platform.exceptions import internal_error_response, is_api_path, not_found_response

logger = structlog.get_logger(__name__)

CHECK_TIMEOUT_SECONDS = 2

TEXTS = {
    "ai_generated_label": "AI-generated — assistance only, not financial/legal advice",
    "ai_info_disclaimer": "AI output is informational only and is not investment advice.",
    "legal_disclaimer": (
        "This is an informational draft, not legal advice. Review it with a qualified lawyer before signing."
    ),
}


# --- Health (plain Django views: not wrapped in the error envelope; load balancers read "status") ---


def health_live(request: HttpRequest) -> JsonResponse:
    return JsonResponse({"status": "ok"})


def _check_postgres() -> str:
    # Runs in a worker thread, which gets its own Django connection; always close it.
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        return "ok"
    except Exception:
        logger.warning("readiness_check_failed", check="postgres", exc_info=True)
        return "error"
    finally:
        connection.close()


def _check_redis() -> str:
    try:
        client = redis.Redis.from_url(
            settings.REDIS_URL, socket_timeout=CHECK_TIMEOUT_SECONDS, socket_connect_timeout=CHECK_TIMEOUT_SECONDS
        )
        try:
            client.ping()
        finally:
            client.close()
        return "ok"
    except Exception:
        logger.warning("readiness_check_failed", check="redis", exc_info=True)
        return "error"


# Checks run in parallel so the worst case is one timeout (~2 s), not the sum of all of them.
_check_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="readiness")


def _run_checks() -> dict[str, str]:
    futures = {"postgres": _check_executor.submit(_check_postgres), "redis": _check_executor.submit(_check_redis)}
    results: dict[str, str] = {}
    for name, future in futures.items():
        try:
            results[name] = future.result(timeout=CHECK_TIMEOUT_SECONDS)
        except FutureTimeout:
            logger.warning("readiness_check_timed_out", check=name)
            results[name] = "error"
    return results


def health_ready(request: HttpRequest) -> JsonResponse:
    checks = _run_checks()
    healthy = all(result == "ok" for result in checks.values())
    return JsonResponse(
        {"status": "ok" if healthy else "unavailable", "checks": checks}, status=200 if healthy else 503
    )


# --- Public config ---


class TextsSerializer(serializers.Serializer[Any]):
    ai_generated_label = serializers.CharField()
    ai_info_disclaimer = serializers.CharField()
    legal_disclaimer = serializers.CharField()


class ConfigSerializer(serializers.Serializer[Any]):
    product_name = serializers.CharField()
    api_version = serializers.CharField()
    provider_modes = serializers.DictField(child=serializers.ChoiceField(choices=["fake", "real", "unconfigured"]))
    payment_provider = serializers.ChoiceField(choices=["stripe", "fake"])
    support_email = serializers.EmailField(allow_null=True)
    features = serializers.DictField(child=serializers.JSONField())
    texts = TextsSerializer()


def build_public_config() -> dict[str, Any]:
    """Public client configuration. Never contains secrets, keys or internal hostnames."""
    modes = providers.modes()
    # Feature keys are lower-case for the web client; the settings service and admin API keep the registry names.
    features = {key.lower(): value for key, value in platform_settings.public().items()}
    features.update(public_config.extra_features())
    return {
        "product_name": settings.PRODUCT_NAME,
        "api_version": "v1",
        "provider_modes": modes,
        "payment_provider": public_config.payment_provider(modes),
        "support_email": public_config.support_email(),
        "features": features,
        "texts": dict(TEXTS),
    }


class ConfigView(APIView):
    authentication_classes = []
    permission_classes = (AllowAny,)

    @extend_schema(
        operation_id="config_retrieve",
        summary="Public client configuration",
        description=(
            "Product name, provider modes, payment provider, support address, feature flags (lower-case keys, "
            "including the AI budget state and enabled social providers) and the shared UI texts."
        ),
        responses={200: ConfigSerializer},
        tags=["platform"],
    )
    def get(self, request: Request) -> Response:
        return Response(build_public_config())


# --- Fallbacks ---


def api_not_found(request: HttpRequest, *args: Any, **kwargs: Any) -> JsonResponse:
    """Catch-all for unknown /api/ paths, so they get the JSON envelope even with DEBUG on (where Django would
    otherwise render its technical 404 page instead of calling handler404)."""
    return not_found_response()


def handler404(request: HttpRequest, exception: Exception) -> HttpResponse:
    if is_api_path(request):
        return not_found_response()
    return page_not_found(request, exception)


def handler500(request: HttpRequest) -> HttpResponse:
    if is_api_path(request):
        return internal_error_response()
    return server_error(request)
