"""Which update the app needs (MOB-F01). Versions follow semver.org: 1.10.0 is newer than 1.9.0, 2.0.0-beta older than
2.0.0."""

import re
from typing import Any
from urllib.parse import urlsplit

from django.conf import settings

_SEMVER = re.compile(r"(\d{1,6})\.(\d{1,6})\.(\d{1,6})(?:-([0-9A-Za-z.-]{1,40}))?(?:\+[0-9A-Za-z.-]{1,40})?", re.ASCII)


def parse(text: str) -> tuple[Any, ...] | None:
    """A value that sorts by semver order, or None when `text` is not a version."""
    match = _SEMVER.fullmatch(text)
    if match is None:
        return None
    pre = match[4]
    numbers = tuple(int(part) for part in match.groups()[:3])
    if pre is None:
        return (*numbers, 1, ())  # a release is newer than its own pre-releases
    # Numbers sort before words, and by their value.
    return (*numbers, 0, tuple((0, int(p), "") if p.isdecimal() else (1, 0, p) for p in pre.split(".")))


def config(platform: str, version: str) -> dict[str, Any]:
    minimum, latest = settings.MOBILE_MIN_VERSION, settings.MOBILE_LATEST_VERSION
    mine, oldest, newest = parse(version), parse(minimum), parse(latest)
    if mine is None or oldest is None or newest is None:  # the API has checked `version`, so it is one of the settings
        raise ValueError("MOBILE_MIN_VERSION and MOBILE_LATEST_VERSION must be versions such as 1.4.2")
    update = "forced" if mine < oldest else "soft" if mine < newest else "none"
    return {
        "update": update,
        "min_supported_version": minimum,
        "latest_version": latest,
        "store_url": settings.MOBILE_STORE_URL_IOS if platform == "ios" else settings.MOBILE_STORE_URL_ANDROID,
        "feature_flags": settings.MOBILE_FEATURE_FLAGS,
        "web_url": str(settings.FRONTEND_BASE_URL).rstrip("/"),
        "link_hosts": link_hosts(),
    }


def link_hosts() -> list[str]:
    """Hosts of the providers from the settings, and our own: the web app and the file storage."""
    own = (urlsplit(str(url)).hostname for url in (settings.FRONTEND_BASE_URL, settings.S3_PUBLIC_ENDPOINT_URL))
    return sorted({*settings.MOBILE_LINK_HOSTS, *(host for host in own if host)})
