from __future__ import annotations

import asyncio

import pytest

from el_ai.telegram.api import TelegramAPIError
from el_ai.integrations.pollinations_images import GeneratedImage, PollinationsImageError
from el_ai.telegram.delivery import DeliveryStore
from el_ai.telegram.media import generate_and_send_image


PNG = b"\x89PNG\r\n\x1a\nsynthetic-image"


def _store(tmp_path):
    store = DeliveryStore(tmp_path / "delivery.sqlite3")
    store.initialize()
    return store


def test_generate_and_send_image_is_idempotent_after_confirmed_delivery(tmp_path):
    class FakeGenerator:
        def __init__(self):
            self.calls = 0

        async def generate_image(self, prompt):
            self.calls += 1
            assert prompt == "یک گربه سامورایی"
            return GeneratedImage(PNG, "generated-image.png", "image/png")

    class FakeAPI:
        def __init__(self):
            self.calls = []

        async def send_photo(self, chat_id, photo, *, filename, caption):
            self.calls.append((chat_id, photo, filename, caption))
            return {"message_id": 800}

    generator, api, store = FakeGenerator(), FakeAPI(), _store(tmp_path)
    first = asyncio.run(generate_and_send_image(
        generator, api, store, update_id=61, chat_id=123, prompt="یک گربه سامورایی"
    ))
    second = asyncio.run(generate_and_send_image(
        generator, api, store, update_id=61, chat_id=123, prompt="یک گربه سامورایی"
    ))

    assert first == "delivered"
    assert second == "already_delivered"
    assert generator.calls == 1
    assert len(api.calls) == 1
    assert api.calls[0][2] == "generated-image.png"
    assert store.chunk_states(61) == (("sent", 800),)


def test_generate_and_send_image_quarantines_provider_unknown_outcome(tmp_path):
    class FakeGenerator:
        def __init__(self):
            self.calls = 0

        async def generate_image(self, prompt):
            self.calls += 1
            raise PollinationsImageError("outcome unknown", outcome_unknown=True)

    class FakeAPI:
        async def send_photo(self, *args, **kwargs):
            raise AssertionError("photo upload must not happen after generation failure")

    generator, store = FakeGenerator(), _store(tmp_path)
    first = asyncio.run(generate_and_send_image(
        generator, FakeAPI(), store, update_id=62, chat_id=123, prompt="landscape"
    ))
    second = asyncio.run(generate_and_send_image(
        generator, FakeAPI(), store, update_id=62, chat_id=123, prompt="landscape"
    ))
    assert first == "quarantined"
    assert second == "quarantined"
    assert generator.calls == 1
    assert store.batch_state(62) == "quarantined"


def test_generate_and_send_image_quarantines_ambiguous_telegram_delivery(tmp_path):
    class FakeGenerator:
        def __init__(self):
            self.calls = 0

        async def generate_image(self, prompt):
            self.calls += 1
            return GeneratedImage(PNG, "generated-image.png", "image/png")

    class FakeAPI:
        def __init__(self):
            self.calls = 0

        async def send_photo(self, *args, **kwargs):
            self.calls += 1
            raise TelegramAPIError("network outcome unknown")

    generator, api, store = FakeGenerator(), FakeAPI(), _store(tmp_path)
    first = asyncio.run(generate_and_send_image(
        generator, api, store, update_id=63, chat_id=123, prompt="landscape"
    ))
    second = asyncio.run(generate_and_send_image(
        generator, api, store, update_id=63, chat_id=123, prompt="landscape"
    ))
    assert first == "quarantined"
    assert second == "quarantined"
    assert generator.calls == 1
    assert api.calls == 1
