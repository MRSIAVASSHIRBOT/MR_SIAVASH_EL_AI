from __future__ import annotations

import base64

import pytest

from el_ai.integrations.conversation_keys import (
    ConversationKeyError,
    KeyringConversationKeyProvider,
)


class _TrustedBackend:
    __module__ = "keyring.backends.Windows"

    priority = 1

    def __init__(self):
        self.items = {}

    def get_password(self, service, account):
        return self.items.get((service, account))

    def set_password(self, service, account, value):
        self.items[(service, account)] = value


class _UntrustedBackend(_TrustedBackend):
    __module__ = "keyring.backends.chainer"


CLIENT_ID = "12345678-1234-4234-8234-123456789abc"


def test_keyring_provider_creates_and_reuses_a_dedicated_32_byte_key():
    backend = _TrustedBackend()
    provider = KeyringConversationKeyProvider(CLIENT_ID, backend=backend)

    assert provider.get_existing_key() is None
    first = provider.get_or_create_key()
    second = provider.get_or_create_key()

    assert len(first) == 32
    assert second == first
    assert provider.get_existing_key() == first
    assert len(backend.items) == 1
    stored_value = next(iter(backend.items.values()))
    assert stored_value == base64.b64encode(first).decode("ascii")


def test_keyring_provider_rejects_untrusted_backend():
    with pytest.raises(ConversationKeyError, match="trusted"):
        KeyringConversationKeyProvider(
            CLIENT_ID,
            backend=_UntrustedBackend(),
        ).get_or_create_key()


def test_keyring_provider_rejects_invalid_stored_key():
    backend = _TrustedBackend()
    backend.set_password(
        KeyringConversationKeyProvider.SERVICE_NAME,
        CLIENT_ID,
        "not-base64",
    )
    with pytest.raises(ConversationKeyError, match="invalid"):
        KeyringConversationKeyProvider(CLIENT_ID, backend=backend).get_or_create_key()


def test_keyring_provider_rejects_wrong_key_length():
    backend = _TrustedBackend()
    backend.set_password(
        KeyringConversationKeyProvider.SERVICE_NAME,
        CLIENT_ID,
        base64.b64encode(b"short").decode("ascii"),
    )
    with pytest.raises(ConversationKeyError, match="32 bytes"):
        KeyringConversationKeyProvider(CLIENT_ID, backend=backend).get_or_create_key()


def test_keyring_provider_requires_a_canonical_installation_uuid():
    with pytest.raises(ConversationKeyError, match="identity"):
        KeyringConversationKeyProvider("not-a-uuid", backend=_TrustedBackend())
