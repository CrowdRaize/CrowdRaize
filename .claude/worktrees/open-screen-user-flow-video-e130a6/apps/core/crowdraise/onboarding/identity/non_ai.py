"""Checks that run inside CrowdRaise with no AI: image shape and legibility. They never auto-pass (module rule 13):
name, date of birth and face need a reader or a face model, so those stay `uncertain` for a person to decide."""

import io

from PIL import Image, ImageStat

from crowdraise.onboarding.identity import CheckOutcome, CheckResult

MIN_LONG, MIN_SHORT = 1000, 600
RATIO_MIN, RATIO_MAX = 1.3, 1.8
MIN_STDDEV = 10.0
ALLOWED_FORMATS = ("JPEG", "PNG")


def _open(data: bytes) -> Image.Image | None:
    try:
        image = Image.open(io.BytesIO(data))
        image.load()
    except Exception:  # noqa: BLE001 - Pillow raises many types for damaged files
        return None
    return image if image.format in ALLOWED_FORMATS else None


def _doc_type(images: list[Image.Image | None], declared: str) -> CheckOutcome:
    if not declared or any(i is None for i in images):
        return CheckOutcome("uncertain")
    for image in images:
        assert image is not None  # noqa: S101 - narrowed above
        long_side, short_side = max(image.size), min(image.size)
        if not RATIO_MIN <= long_side / short_side <= RATIO_MAX:
            return CheckOutcome("uncertain")
    return CheckOutcome("pass")


def _legibility(images: list[Image.Image | None]) -> CheckOutcome:
    for image in images:
        if image is None:
            return CheckOutcome("fail")
        if max(image.size) < MIN_LONG or min(image.size) < MIN_SHORT:
            return CheckOutcome("fail")
        if ImageStat.Stat(image.convert("L")).stddev[0] < MIN_STDDEV:  # a blank or flat picture
            return CheckOutcome("fail")
    return CheckOutcome("pass")


def run(*, id_front: bytes, id_back: bytes, document_type: str) -> CheckResult:
    images = [_open(id_front), _open(id_back)]
    return CheckResult(
        {
            "doc_type": _doc_type(images, document_type),
            "legibility": _legibility(images),
            "name_match": CheckOutcome("uncertain"),
            "dob_match": CheckOutcome("uncertain"),
            "face_match": CheckOutcome("uncertain"),
        }
    )
