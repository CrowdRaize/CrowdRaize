"""WCAG 2.1 relative luminance and contrast ratio calculations (no external library, POC-F15)."""

from __future__ import annotations

import re

_HEX_RE = re.compile(r"^#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})$")


def parse_hex_color(hex_str: str) -> tuple[int, int, int]:
    """Parse `#RRGGBB` or `#RGB` into `(r, g, b)` integers 0..255."""
    m = _HEX_RE.fullmatch(hex_str.strip())
    if not m:
        raise ValueError(f"Invalid hex color: {hex_str!r}")
    digits = m.group(1)
    if len(digits) == 3:
        digits = "".join(ch * 2 for ch in digits)
    return int(digits[0:2], 16), int(digits[2:4], 16), int(digits[4:6], 16)


def _linearize(channel_255: int) -> float:
    srgb = channel_255 / 255.0
    if srgb <= 0.03928:
        return srgb / 12.92
    return float(((srgb + 0.055) / 1.055) ** 2.4)


def relative_luminance(hex_str: str) -> float:
    """Compute WCAG 2.1 relative luminance in `[0.0, 1.0]`."""
    r, g, b = parse_hex_color(hex_str)
    return 0.2126 * _linearize(r) + 0.7152 * _linearize(g) + 0.0722 * _linearize(b)


def contrast_ratio(hex_a: str, hex_b: str) -> float:
    """Compute WCAG 2.1 contrast ratio in `[1.0, 21.0]`."""
    la = relative_luminance(hex_a)
    lb = relative_luminance(hex_b)
    lighter = max(la, lb)
    darker = min(la, lb)
    return (lighter + 0.05) / (darker + 0.05)


def best_text_contrast(bg_hex: str) -> float:
    """Return the better WCAG contrast ratio of white (`#FFFFFF`) or black (`#000000`) text on `bg_hex`."""
    return max(contrast_ratio("#FFFFFF", bg_hex), contrast_ratio("#000000", bg_hex))
