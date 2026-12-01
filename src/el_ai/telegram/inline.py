"""Pure result builder for the public Telegram Inline Mode text helper."""

from __future__ import annotations

import hashlib


MAX_INLINE_QUERY_CHARACTERS = 256


def build_inline_results(query: str) -> list[dict[str, object]]:
    """Build deterministic, non-personal text results; never reads private conversation state."""
    if (
        not isinstance(query, str)
        or len(query) > MAX_INLINE_QUERY_CHARACTERS
        or any(ord(character) < 32 or ord(character) == 127 for character in query)
    ):
        raise ValueError("Inline query must contain at most 256 printable characters")

    normalized = query.strip()
    if not normalized:
        return [{
            "type": "article",
            "id": "inline-help",
            "title": "راهنمای استفاده",
            "description": "متن موردنظر را بعد از نام ربات بنویس.",
            "input_message_content": {
                "message_text": "برای استفاده، بعد از نام کاربری ربات متن موردنظر را وارد کن."
            },
        }]

    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]
    return [
        {
            "type": "article",
            "id": f"text-{digest}",
            "title": "ارسال متن",
            "description": normalized[:120],
            "input_message_content": {"message_text": normalized},
        },
        {
            "type": "article",
            "id": f"quote-{digest}",
            "title": "ارسال به‌شکل نقل‌قول",
            "description": "متن انتخاب‌شده را داخل گیومه بفرست.",
            "input_message_content": {"message_text": f"«{normalized}»"},
        },
    ]
