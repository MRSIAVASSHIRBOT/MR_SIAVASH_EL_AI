"""Installation-scoped conversation encryption keys stored only in a trusted OS keyring."""

from __future__ import annotations

import base64
import binascii
import secrets
from uuid import UUID


class ConversationKeyError(RuntimeError):
    """Protected conversation-key storage is unavailable or invalid."""


class KeyringConversationKeyProvider:
    """Get or create a dedicated AES-256 key in the trusted OS credential vault.

    This uses a distinct keyring service from HUB pairing credentials. Keys are
    never written to the project state directory, environment, logs or source.
    """

    SERVICE_NAME = "MR_SIAVASH_EL_AI_CONVERSATION_STORE"
    _TRUSTED_BACKENDS = (
        "keyring.backends.Windows",
        "keyring.backends.macOS",
        "keyring.backends.SecretService",
        "keyring.backends.kwallet",
        "keyring.backends.libsecret",
    )

    def __init__(self, client_id: str, *, backend=None) -> None:
        try:
            self._client_id = str(UUID(client_id))
        except (ValueError, TypeError, AttributeError) as exc:
            raise ConversationKeyError("Conversation key identity is invalid") from exc
        self._backend = backend

    def _get_backend(self):
        backend = self._backend
        if backend is None:
            try:
                import keyring

                backend = keyring.get_keyring()
            except Exception as exc:
                raise ConversationKeyError(
                    "Trusted operating-system keyring is unavailable"
                ) from exc
        module = backend.__class__.__module__
        if (
            getattr(backend, "priority", 0) <= 0
            or not any(module.startswith(prefix) for prefix in self._TRUSTED_BACKENDS)
        ):
            raise ConversationKeyError(
                "No trusted operating-system keyring backend is configured"
            )
        self._backend = backend
        return backend

    @staticmethod
    def _decode_key(value: object) -> bytes:
        if not isinstance(value, str) or not value:
            raise ConversationKeyError("Stored conversation key is invalid")
        try:
            key = base64.b64decode(value, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ConversationKeyError("Stored conversation key is invalid") from exc
        if len(key) != 32:
            raise ConversationKeyError("Stored conversation key must be 32 bytes")
        return key

    def get_existing_key(self) -> bytes | None:
        """Return the stored key without creating a replacement when it is missing."""
        backend = self._get_backend()
        try:
            encoded = backend.get_password(self.SERVICE_NAME, self._client_id)
            return None if encoded is None else self._decode_key(encoded)
        except ConversationKeyError:
            raise
        except Exception as exc:
            raise ConversationKeyError(
                "Could not read the protected conversation key"
            ) from exc

    def get_or_create_key(self) -> bytes:
        """Return the existing key or create one, then verify the keyring read-back."""
        backend = self._get_backend()
        try:
            encoded = backend.get_password(self.SERVICE_NAME, self._client_id)
            if encoded is not None:
                return self._decode_key(encoded)

            candidate = base64.b64encode(secrets.token_bytes(32)).decode("ascii")
            backend.set_password(self.SERVICE_NAME, self._client_id, candidate)
            stored = backend.get_password(self.SERVICE_NAME, self._client_id)
            if stored is None:
                raise ConversationKeyError(
                    "Conversation key could not be verified in the keyring"
                )
            return self._decode_key(stored)
        except ConversationKeyError:
            raise
        except Exception as exc:
            raise ConversationKeyError(
                "Could not access the protected conversation key"
            ) from exc
