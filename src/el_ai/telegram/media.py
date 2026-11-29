"""Idempotent Telegram image delivery for generated media."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from el_ai.integrations.pollinations_images import PollinationsImageClient, PollinationsImageError
from el_ai.telegram.api import TelegramAPIError
from el_ai.telegram.delivery import DeliveryStore


async def generate_and_send_image(
    generator: PollinationsImageClient,
    api: Any,
    store: DeliveryStore,
    *,
    update_id: int,
    chat_id: int,
    prompt: str,
) -> str:
    """Generate and send one image; uncertain outcomes are quarantined, never replayed."""
    if (
        not isinstance(prompt, str)
        or not prompt.strip()
        or len(prompt) > 600
        or any(ord(char) < 0x20 or ord(char) == 0x7F for char in prompt)
    ):
        return "invalid_input"
    marker = json.dumps(
        {
            "action": "pollinations-image-v1",
            "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    state = store.prepare_update(update_id, chat_id, [marker])
    if state == "sent":
        return "already_delivered"
    if state == "quarantined":
        return "quarantined"
    if not store.begin_chunk(update_id, 0):
        return "quarantined"

    try:
        image = await generator.generate_image(prompt)
        result = await api.send_photo(
            chat_id,
            image.content,
            filename=image.filename,
            caption="تصویر تولیدشده با هوش مصنوعی",
        )
    except (PollinationsImageError, TelegramAPIError):
        store.mark_unknown(update_id, 0)
        return "quarantined"
    except Exception:
        store.mark_unknown(update_id, 0)
        raise

    message_id = result.get("message_id") if isinstance(result, dict) else None
    if isinstance(message_id, bool) or not isinstance(message_id, int) or message_id < 1:
        store.mark_unknown(update_id, 0)
        return "quarantined"
    store.mark_sent(update_id, 0, message_id)
    return "delivered"
