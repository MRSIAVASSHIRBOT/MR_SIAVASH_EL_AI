from __future__ import annotations

import asyncio

import pytest

from el_ai.telegram.api import TelegramAPIError
from el_ai.telegram.delivery import DeliveryStore
from el_ai.telegram.polls import PollSpec, parse_poll_command, send_update_poll


def test_parse_regular_poll_command():
    spec = parse_poll_command("/poll بهترین زبان برنامه‌نویسی؟ | Python ; JavaScript ; Rust")
    assert spec == PollSpec(
        question="بهترین زبان برنامه‌نویسی؟",
        options=("Python", "JavaScript", "Rust"),
        poll_type="regular",
        correct_option_id=None,
    )


def test_parse_quiz_uses_first_option_as_the_correct_answer():
    spec = parse_poll_command("/quiz حاصل ۲ + ۲؟ | ۴ ; ۳ ; ۵")
    assert spec.poll_type == "quiz"
    assert spec.correct_option_id == 0
    assert spec.options[0] == "۴"


@pytest.mark.parametrize(
    "text",
    [
        "/poll",
        "/poll پرسش بدون جداکننده",
        "/poll پرسش | فقط یک گزینه",
        "/poll پرسش | گزینه ۱ ;",
        "/unknown پرسش | الف ; ب",
    ],
)
def test_parse_poll_rejects_ambiguous_or_invalid_input(text):
    with pytest.raises(ValueError):
        parse_poll_command(text)


def test_parse_poll_rejects_too_many_options():
    options = " ; ".join(f"گزینه {index}" for index in range(13))
    with pytest.raises(ValueError, match="۲ تا ۱۲"):
        parse_poll_command(f"/poll پرسش | {options}")


def test_parse_poll_rejects_overlong_question_and_options():
    with pytest.raises(ValueError, match="پرسش"):
        parse_poll_command("/poll " + "x" * 301 + " | a ; b")
    with pytest.raises(ValueError, match="گزینه"):
        parse_poll_command("/poll question | " + "x" * 101 + " ; b")


def test_send_update_poll_is_idempotent_after_confirmed_delivery(tmp_path):
    store = DeliveryStore(tmp_path / "delivery.sqlite3")
    store.initialize()

    class FakeAPI:
        def __init__(self):
            self.calls = []

        async def send_poll(self, *args, **kwargs):
            self.calls.append((args, kwargs))
            return {"message_id": 700}

    api = FakeAPI()
    spec = parse_poll_command("/quiz answer? | yes ; no")
    first = asyncio.run(send_update_poll(api, store, update_id=51, chat_id=123, spec=spec))
    second = asyncio.run(send_update_poll(api, store, update_id=51, chat_id=123, spec=spec))

    assert first == "delivered"
    assert second == "already_delivered"
    assert len(api.calls) == 1
    assert api.calls[0][1]["poll_type"] == "quiz"
    assert api.calls[0][1]["correct_option_id"] == 0
    assert store.chunk_states(51) == (("sent", 700),)


def test_send_update_poll_quarantines_changed_payload_for_same_update(tmp_path):
    store = DeliveryStore(tmp_path / "delivery.sqlite3")
    store.initialize()

    class FakeAPI:
        def __init__(self):
            self.calls = 0

        async def send_poll(self, *args, **kwargs):
            self.calls += 1
            return {"message_id": 701}

    api = FakeAPI()
    first = parse_poll_command("/poll question? | alpha ; beta")
    changed = parse_poll_command("/poll changed? | alpha ; beta")
    assert asyncio.run(send_update_poll(api, store, update_id=52, chat_id=123, spec=first)) == "delivered"
    assert asyncio.run(send_update_poll(api, store, update_id=52, chat_id=123, spec=changed)) == "quarantined"
    assert api.calls == 1


def test_send_update_poll_quarantines_ambiguous_remote_outcome(tmp_path):
    store = DeliveryStore(tmp_path / "delivery.sqlite3")
    store.initialize()

    class FakeAPI:
        def __init__(self):
            self.calls = 0

        async def send_poll(self, *args, **kwargs):
            self.calls += 1
            raise TelegramAPIError("ambiguous transport failure")

    api = FakeAPI()
    spec = parse_poll_command("/poll question? | alpha ; beta")
    with pytest.raises(TelegramAPIError, match="ambiguous"):
        asyncio.run(send_update_poll(api, store, update_id=53, chat_id=123, spec=spec))
    assert asyncio.run(send_update_poll(api, store, update_id=53, chat_id=123, spec=spec)) == "quarantined"
    assert api.calls == 1
    assert store.batch_state(53) == "quarantined"
