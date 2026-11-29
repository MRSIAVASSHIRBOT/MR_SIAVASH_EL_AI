"""Pollinations image API adapter with explicit, secret-backed configuration."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from urllib.parse import quote

import httpx


MAX_PROMPT_CHARS = 600
MAX_IMAGE_BYTES = 10_000_000
_PNG_SIGNATURE = bytes.fromhex("89504e470d0a1a0a")
_JPEG_SIGNATURE = bytes.fromhex("ffd8ff")
_MODEL_PATTERN = re.compile(r"^[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+){0,2}$")


class PollinationsImageError(RuntimeError):
    """Sanitized image-generation failure."""

    def __init__(self, message: str, *, outcome_unknown: bool = False) -> None:
        super().__init__(message)
        self.outcome_unknown = outcome_unknown


@dataclass(frozen=True, slots=True)
class GeneratedImage:
    content: bytes
    filename: str
    content_type: str


class PollinationsImageClient:
    """Calls the fixed Pollinations API origin; it never accepts arbitrary URLs."""

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        timeout_seconds: int = 90,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not isinstance(api_key, str) or not api_key.startswith("sk_") or len(api_key) < 12:
            raise ValueError("A Pollinations secret API key (sk_) is required")
        if (
            not isinstance(model, str)
            or not _MODEL_PATTERN.fullmatch(model)
            or any(part in {".", ".."} for part in model.split("/"))
        ):
            raise ValueError("Pollinations image model identifier is invalid")
        if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, int) or not 10 <= timeout_seconds <= 180:
            raise ValueError("Pollinations timeout must be between 10 and 180 seconds")
        self._model = model
        self._client = httpx.AsyncClient(
            base_url="https://gen.pollinations.ai",
            headers={"Authorization": f"Bearer {api_key}", "Accept": "image/jpeg,image/png"},
            timeout=httpx.Timeout(timeout_seconds),
            transport=transport,
            follow_redirects=False,
        )

    @classmethod
    def from_env(cls) -> PollinationsImageClient | None:
        """Return None unless both key and model are explicitly configured."""
        api_key = os.getenv("POLLINATIONS_API_KEY", "").strip()
        model = os.getenv("POLLINATIONS_IMAGE_MODEL", "").strip()
        if not api_key and not model:
            return None
        if not api_key or not model:
            raise ValueError("POLLINATIONS_API_KEY and POLLINATIONS_IMAGE_MODEL must be set together")
        return cls(api_key, model)

    async def generate_image(self, prompt: str) -> GeneratedImage:
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > MAX_PROMPT_CHARS:
            raise ValueError("Image prompt must contain 1 to 600 characters")
        if any(ord(char) < 0x20 or ord(char) == 0x7F for char in prompt):
            raise ValueError("Image prompt contains unsupported control characters")
        try:
            prompt.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise ValueError("Image prompt contains invalid Unicode") from exc

        path = "/image/" + quote(prompt.strip(), safe="")
        path = "/image/" + quote(prompt.strip(), safe="")
        try:
            async with self._client.stream(
                "GET",
                path,
                params={
                    "model": self._model,
                    "width": 1024,
                    "height": 1024,
                },
            ) as response:
                if response.status_code != 200:
                    unknown = response.status_code >= 500
                    raise PollinationsImageError(
                        "Image provider rejected the request or is temporarily unavailable.",
                        outcome_unknown=unknown,
                    )
                content_type = response.headers.get("content-type", "").split(";", 1)[0].lower()
                declared_length = response.headers.get("content-length")
                if declared_length:
                    try:
                        if int(declared_length) > MAX_IMAGE_BYTES:
                            raise PollinationsImageError(
                                "Generated image exceeds the upload limit."
                            )
                    except ValueError:
                        raise PollinationsImageError(
                            "Image provider returned an invalid content length."
                        ) from None
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > MAX_IMAGE_BYTES:
                        raise PollinationsImageError(
                            "Generated image exceeds the upload limit."
                        )
                content = bytes(body)
        except PollinationsImageError:
            raise
        except httpx.HTTPError:
            # The provider may have completed generation before a network timeout.
            raise PollinationsImageError(
                "Image generation outcome is unknown; do not retry automatically.",
                outcome_unknown=True,
            ) from None

        if not 1 <= len(content) <= MAX_IMAGE_BYTES:
            raise PollinationsImageError("Image provider returned an empty image.")
        if content_type == "image/png" and content.startswith(b"\\x89PNG\\r\\n\\x1a\\n"):
            return GeneratedImage(content, "generated-image.png", "image/png")
        if content_type in {"image/jpeg", "image/jpg"} and content.startswith(b"\\xff\\xd8\\xff"):
            return GeneratedImage(content, "generated-image.jpg", "image/jpeg")
        raise PollinationsImageError("Image provider returned an unsupported or invalid image.")

    async def close(self) -> None:
        await self._client.aclose()
