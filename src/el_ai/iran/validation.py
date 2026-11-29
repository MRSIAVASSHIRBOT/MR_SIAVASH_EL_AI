"""Offline validators for Iranian public identifiers; never perform identity lookup."""

from __future__ import annotations

import re


_DIGIT_TRANSLATION = str.maketrans(
    "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩",
    "01234567890123456789",
)


def normalize_digits(value: str) -> str:
    """Normalize Persian and Arabic-Indic decimal digits to ASCII."""
    if not isinstance(value, str):
        raise TypeError("Identifier must be text")
    return value.translate(_DIGIT_TRANSLATION)


def is_valid_iranian_national_id(value: str) -> bool:
    """Validate only the 10-digit format and checksum, not a person's identity."""
    candidate = normalize_digits(value.strip())
    if not re.fullmatch(r"[0-9]{10}", candidate):
        return False
    if len(set(candidate)) == 1:
        return False

    weighted_sum = sum(int(candidate[index]) * (10 - index) for index in range(9))
    remainder = weighted_sum % 11
    expected = remainder if remainder < 2 else 11 - remainder
    return int(candidate[9]) == expected
