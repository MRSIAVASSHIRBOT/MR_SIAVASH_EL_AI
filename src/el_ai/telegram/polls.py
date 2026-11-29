"""Validated native Telegram poll/quiz command parsing and idempotent delivery."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from el_ai.telegram.api import TelegramAPIError
from el_ai.telegram.delivery import DeliveryStore


@dataclass(frozen=True, slots=True)
class PollSpec:
    question: str
    options: tuple[str, ...]
    poll_type: str
    correct_option_id: int | None = None


def parse_poll_command(text: str) -> PollSpec:
    """Parse /poll or /quiz question | option 1 ; option 2.

    For /quiz the first option is the correct answer. The parser never guesses
    from message content and rejects ambiguous or incomplete commands.
    """
    if not isinstance(text, str):
        raise ValueError("متن دستور نظرسنجی معتبر نیست.")
    parts = text.strip().split(maxsplit=1)
    if not parts:
        raise ValueError("دستور خالی است.")
    command = parts[0].split("@", 1)[0].lower()
    if command not in {"/poll", "/quiz"} or len(parts) != 2:
        raise ValueError("روش استفاده: /poll پرسش | گزینه ۱ ; گزینه ۲")
    question_part, separator, options_part = parts[1].partition("|")
    question = question_part.strip()
    options = tuple(option.strip() for option in options_part.split(";")) if separator else ()
    if not question or len(question.encode("utf-16-le")) // 2 > 300:
        raise ValueError("پرسش باید بین ۱ تا ۳۰۰ واحد UTF-16 باشد.")
    if not 2 <= len(options) <= 12:
        raise ValueError("باید بین ۲ تا ۱۲ گزینه وارد کنی.")
    if any(not option for option in options):
        raise ValueError("هیچ گزینه‌ای نباید خالی باشد.")
    if any(len(option.encode("utf-16-le")) // 2 > 100 for option in options):
        raise ValueError("هر گزینه حداکثر ۱۰۰ واحد UTF-16 می‌تواند باشد.")
    is_quiz = command == "/quiz"
    return PollSpec(
        question=question,
        options=options,
        poll_type="quiz" if is_quiz else "regular",
        correct_option_id=0 if is_quiz else None,
    )


def _fingerprint_payload(spec: PollSpec, *, is_anonymous: bool, allows_multiple_answers: bool) -> str:
    return json.dumps(
        {
            "action": "telegram_poll_v1",
            "question": spec.question,
            "options": list(spec.options),
            "type": spec.poll_type,
            "correct_option_id": spec.correct_option_id,
            "is_anonymous": is_anonymous,
            "allows_multiple_answers": allows_multiple_answers,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


async def send_update_poll(
    api: Any,
    store: DeliveryStore,
    *,
    update_id: int,
    chat_id: int,
    spec: PollSpec,
) -> str:
    """Deliver a poll once per Telegram update using the durable outbox state machine.

    The outbox stores only a digest of the poll payload. A network outcome that
    cannot be confirmed is quarantined and never blindly replayed.
    """
    is_anonymous = True
    allows_multiple_answers = False
    marker = _fingerprint_payload(
        spec,
        is_anonymous=is_anonymous,
        allows_multiple_answers=allows_multiple_answers,
    )
    state = store.prepare_update(update_id, chat_id, [marker])
    if state == "sent":
        return "already_delivered"
    if state == "quarantined":
        return "quarantined"
    if not store.begin_chunk(update_id, 0):
        return "quarantined"

    try:
        result = await api.send_poll(
            chat_id,
            spec.question,
            list(spec.options),
            poll_type=spec.poll_type,
            is_anonymous=is_anonymous,
            allows_multiple_answers=allows_multiple_answers,
            correct_option_id=spec.correct_option_id,
        )
    except TelegramAPIError as exc:
        if exc.definitely_not_sent:
            store.mark_pending_after_rejection(update_id, 0)
        else:
            store.mark_unknown(update_id, 0)
        raise
    except Exception:
        store.mark_unknown(update_id, 0)
        raise

    message_id = result.get("message_id") if isinstance(result, dict) else None
    if isinstance(message_id, bool) or not isinstance(message_id, int) or message_id < 1:
        store.mark_unknown(update_id, 0)
        return "quarantined"
    store.mark_sent(update_id, 0, message_id)
    return "delivered"
