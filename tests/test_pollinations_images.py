from __future__ import annotations

import httpx
import pytest

from el_ai.integrations.pollinations_images import (
    GeneratedImage,
    PollinationsImageClient,
    PollinationsImageError,
)


PNG = b"\x89PNG\r\n\x1a\n" + b"synthetic-png-data"


def test_from_env_is_disabled_without_configuration(monkeypatch):
    monkeypatch.delenv("POLLINATIONS_API_KEY", raising=False)
    monkeypatch.delenv("POLLINATIONS_IMAGE_MODEL", raising=False)
    assert PollinationsImageClient.from_env() is None


@pytest.mark.parametrize(
    "key,model",
    [
        ("sk_test-secret-key-12345", ""),
        ("", "provider/model"),
    ],
)
def test_from_env_requires_key_and_model_together(monkeypatch, key, model):
    monkeypatch.setenv("POLLINATIONS_API_KEY", key)
    monkeypatch.setenv("POLLINATIONS_IMAGE_MODEL", model)
    with pytest.raises(ValueError, match="must be set together"):
        PollinationsImageClient.from_env()


def test_client_rejects_non_secret_key_and_invalid_model():
    with pytest.raises(ValueError, match="secret API key"):
        PollinationsImageClient("pk_public-test-12345", "provider/model")
    with pytest.raises(ValueError, match="model identifier"):
        PollinationsImageClient("sk_test-secret-key-12345", "../unsafe")


@pytest.mark.asyncio
async def test_generate_image_uses_fixed_api_origin_bearer_key_and_bounded_model():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(
            200,
            headers={"content-type": "image/png", "content-length": str(len(PNG))},
            content=PNG,
        )

    client = PollinationsImageClient(
        "sk_test-secret-key-12345",
        "provider/test-model",
        transport=httpx.MockTransport(handler),
    )
    image = await client.generate_image("یک گربه سامورایی")
    assert isinstance(image, GeneratedImage)
    assert image.content == PNG
    assert image.filename == "generated-image.png"
    request = calls[0]
    assert request.url.scheme == "https"
    assert request.url.host == "gen.pollinations.ai"
    assert request.url.path.startswith("/image/")
    assert request.url.params["model"] == "provider/test-model"
    assert request.url.params["width"] == "1024"
    assert request.headers["authorization"] == "Bearer sk_test-secret-key-12345"
    await client.close()


@pytest.mark.asyncio
async def test_generate_image_accepts_jpeg_with_valid_signature():
    jpeg = b"\xff\xd8\xffsynthetic-jpeg"

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "image/jpeg"}, content=jpeg)

    client = PollinationsImageClient(
        "sk_test-secret-key-12345",
        "provider/test-model",
        transport=httpx.MockTransport(handler),
    )
    image = await client.generate_image("a tree")
    assert image.content_type == "image/jpeg"
    assert image.filename == "generated-image.jpg"
    await client.close()


@pytest.mark.asyncio
async def test_generate_image_rejects_non_image_and_oversized_payloads():
    for headers, payload in [
        ({"content-type": "text/html"}, b"<html>error</html>"),
        ({"content-type": "image/png"}, b"not-png"),
        (
            {"content-type": "image/png"},
            b"\x89PNG\r\n\x1a\n" + b"x" * (10_000_001),
        ),
        (
            {"content-type": "image/png", "content-length": "10000001"},
            b"\x89PNG\r\n\x1a\n",
        ),
    ]:
        def handler(_request: httpx.Request, response_headers=headers, body=payload) -> httpx.Response:
            return httpx.Response(200, headers=response_headers, content=body)

        client = PollinationsImageClient(
            "sk_test-secret-key-12345",
            "provider/test-model",
            transport=httpx.MockTransport(handler),
        )
        with pytest.raises(PollinationsImageError):
            await client.generate_image("test prompt")
        await client.close()


@pytest.mark.asyncio
async def test_generate_image_sanitizes_provider_rejection_without_leaking_key():
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(402, text="private billing details and secret-key")

    client = PollinationsImageClient(
        "sk_test-secret-key-12345",
        "provider/test-model",
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(PollinationsImageError) as error:
        await client.generate_image("test prompt")
    assert "private billing details" not in str(error.value)
    assert "sk_test-secret-key-12345" not in str(error.value)
    assert error.value.outcome_unknown is False
    await client.close()


@pytest.mark.asyncio
async def test_generate_image_marks_network_timeout_as_unknown_and_does_not_expose_url():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timeout", request=request)

    client = PollinationsImageClient(
        "sk_test-secret-key-12345",
        "provider/test-model",
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(PollinationsImageError) as error:
        await client.generate_image("test prompt")
    assert error.value.outcome_unknown is True
    assert "sk_test-secret-key-12345" not in str(error.value)
    assert "gen.pollinations.ai" not in str(error.value)
    await client.close()


@pytest.mark.parametrize("prompt", ["", "   ", "x" * 601, "bad\x00prompt"])
@pytest.mark.asyncio
async def test_generate_image_rejects_invalid_prompt_before_network_io(prompt):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, headers={"content-type": "image/png"}, content=PNG)

    client = PollinationsImageClient(
        "sk_test-secret-key-12345",
        "provider/test-model",
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(ValueError):
        await client.generate_image(prompt)
    assert calls == []
    await client.close()


@pytest.mark.asyncio
async def test_generate_image_accepts_unqualified_model_id():
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "image/png"}, content=PNG)

    client = PollinationsImageClient(
        "sk_test-secret-key-12345",
        "flux",
        transport=httpx.MockTransport(handler),
    )
    image = await client.generate_image("simple model name")
    assert image.content == PNG
    await client.close()
