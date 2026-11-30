import hashlib
import hmac
import json
import re
import time
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from el_ai.telegram import bridge as bridge_module
from el_ai.telegram.bridge import (
    BridgeJob,
    TelegramBridgeClient,
    TelegramBridgeError,
    _MAX_RESPONSE_BYTES,
)


SECRET = "bridge-shared-secret-material-at-least-32"
LEASE = "a" * 64


def _job_payload():
    return {
        "job_id": str(uuid4()),
        "chat_id": 123456,
        "telegram_user_id": 123456,
        "payload": {"command": "status"},
        "attempts": 1,
        "lease_token": LEASE,
    }


def _assert_signature(request: httpx.Request) -> bytes:
    body = request.read()
    timestamp = request.headers["X-Bridge-Timestamp"]
    nonce = request.headers["X-Bridge-Nonce"]
    supplied = request.headers["X-Bridge-Signature"]
    assert re.fullmatch(r"\d{10}", timestamp)
    assert abs(int(time.time()) - int(timestamp)) <= 60
    assert re.fullmatch(r"[A-Za-z0-9_-]{20,80}", nonce)
    message = "\n".join(
        (
            timestamp,
            nonce,
            request.method,
            request.url.path,
            hashlib.sha256(body).hexdigest(),
        )
    ).encode()
    expected = hmac.new(SECRET.encode(), message, hashlib.sha256).hexdigest()
    assert hmac.compare_digest(supplied, expected)
    return body


@pytest.mark.asyncio
async def test_pull_signs_exact_body_and_parses_leased_job():
    job = _job_payload()
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        body = _assert_signature(request)
        assert request.headers["Accept-Encoding"] == "identity"
        assert json.loads(body) == {}
        return httpx.Response(200, json={"job": job})

    client = TelegramBridgeClient(
        "https://bridge.example.test",
        SECRET,
        transport=httpx.MockTransport(handler),
    )
    result = await client.pull()

    assert isinstance(result, BridgeJob)
    assert result.job_id == job["job_id"]
    assert result.payload == {"command": "status"}
    assert result.lease_token == LEASE
    assert calls[0].url.path == "/bridge/pull"
    await client.close()


@pytest.mark.asyncio
async def test_pull_returns_none_for_empty_queue():
    client = TelegramBridgeClient(
        "https://bridge.example.test",
        SECRET,
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json={"job": None})
        ),
    )
    assert await client.pull() is None
    await client.close()


@pytest.mark.asyncio
async def test_complete_signs_lease_bound_reply():
    job_data = _job_payload()
    job = TelegramBridgeClient._parse_job(job_data)
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(_assert_signature(request)))
        return httpx.Response(200, json={"ok": True})

    client = TelegramBridgeClient(
        "https://bridge.example.test",
        SECRET,
        transport=httpx.MockTransport(handler),
    )
    await client.complete(job, "پاسخ امن ✨")

    assert calls == [{
        "job_id": job.job_id,
        "lease_token": LEASE,
        "reply": "پاسخ امن ✨",
    }]
    await client.close()


@pytest.mark.asyncio
async def test_complete_accepts_exact_worker_utf16_reply_limit():
    job = TelegramBridgeClient._parse_job(_job_payload())
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(_assert_signature(request))
        calls.append(body["reply"])
        return httpx.Response(200, json={"ok": True})

    client = TelegramBridgeClient(
        "https://bridge.example.test",
        SECRET,
        transport=httpx.MockTransport(handler),
    )
    reply = "😀" * 1950
    await client.complete(job, reply)

    assert calls == [reply]
    assert len(calls[0].encode("utf-16-le")) // 2 == 3900
    await client.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reply",
    ["x" * 3901, "😀" * 1951, "x" * 3899 + "😀"],
)
async def test_complete_rejects_replies_over_worker_utf16_limit_before_network(reply):
    job = TelegramBridgeClient._parse_job(_job_payload())
    calls = []
    client = TelegramBridgeClient(
        "https://bridge.example.test",
        SECRET,
        transport=httpx.MockTransport(
            lambda request: calls.append(request) or httpx.Response(200, json={"ok": True})
        ),
    )

    with pytest.raises(ValueError, match="1 to 3900 Telegram UTF-16 units"):
        await client.complete(job, reply)

    assert calls == []
    await client.close()


@pytest.mark.asyncio
async def test_expired_lease_is_reported_without_response_body():
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(409, json={"error": "lease_not_valid", "secret": "do-not-leak"})

    client = TelegramBridgeClient(
        "https://bridge.example.test",
        SECRET,
        transport=httpx.MockTransport(handler),
    )
    job = TelegramBridgeClient._parse_job(_job_payload())
    with pytest.raises(TelegramBridgeError) as error:
        await client.complete(job, "reply")
    assert error.value.status_code == 409
    assert "do-not-leak" not in str(error.value)
    assert error.value.__suppress_context__ is True
    await client.close()


@pytest.mark.parametrize(
    "mutate",
    [
        lambda value: value.update(chat_id=True),
        lambda value: value.update(telegram_user_id=-1),
        lambda value: value.update(attempts=0),
        lambda value: value.update(lease_token="short"),
        lambda value: value.update(payload=[]),
        lambda value: value.update(job_id="not-a-uuid"),
    ],
)
def test_job_parser_rejects_invalid_lease_envelopes(mutate):
    value = _job_payload()
    mutate(value)
    with pytest.raises(TelegramBridgeError, match="invalid job"):
        TelegramBridgeClient._parse_job(value)


@pytest.mark.asyncio
async def test_pull_rejects_unexpected_response_shape():
    client = TelegramBridgeClient(
        "https://bridge.example.test",
        SECRET,
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json={"job": None, "extra": True})
        ),
    )
    with pytest.raises(TelegramBridgeError, match="invalid pull response"):
        await client.pull()
    await client.close()


def test_bridge_client_requires_https_and_a_strong_shared_secret():
    with pytest.raises(ValueError, match="HTTPS"):
        TelegramBridgeClient("http://bridge.example.test", SECRET)
    with pytest.raises(ValueError, match="32 characters"):
        TelegramBridgeClient("https://bridge.example.test", "short")


@pytest.mark.parametrize(
    "base_url",
    [
        "https://bridge.example.test/telegram/webhook",
        "https://bridge.example.test/bridge/pull",
        "https://user:pass@bridge.example.test",
    ],
)
def test_bridge_client_rejects_non_origin_urls(base_url):
    with pytest.raises(ValueError, match="Bridge URL"):
        TelegramBridgeClient(base_url, SECRET)


@pytest.mark.parametrize(
    "timeout_seconds",
    [True, False, "8", 0, 2, 31, float("nan"), float("inf"), float("-inf"), 10**1000],
)
def test_bridge_client_rejects_non_numeric_non_finite_or_unbounded_timeouts(timeout_seconds):
    with pytest.raises(ValueError, match="Bridge timeout"):
        TelegramBridgeClient(
            "https://bridge.example.test",
            SECRET,
            timeout_seconds=timeout_seconds,
        )

@pytest.mark.asyncio
async def test_pull_rejects_non_json_success_response_without_exposing_body():
    client = TelegramBridgeClient(
        "https://bridge.example.test",
        SECRET,
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(
                200,
                text="private upstream response",
                headers={"content-type": "text/html; charset=utf-8"},
            )
        ),
    )
    with pytest.raises(TelegramBridgeError, match="invalid response") as error:
        await client.pull()
    assert "private upstream response" not in str(error.value)
    await client.close()


@pytest.mark.asyncio
async def test_pull_rejects_declared_oversized_response_before_json_parsing():
    client = TelegramBridgeClient(
        "https://bridge.example.test",
        SECRET,
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(
                200,
                content=b'{"job":null}',
                headers={
                    "content-type": "application/json",
                    "content-length": str(_MAX_RESPONSE_BYTES + 1),
                },
            )
        ),
    )
    with pytest.raises(TelegramBridgeError, match="exceeded the allowed size"):
        await client.pull()
    await client.close()


@pytest.mark.asyncio
async def test_pull_rejects_oversized_chunked_response_without_content_length():
    class OversizedStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b" " * (_MAX_RESPONSE_BYTES + 1)

        async def aclose(self):
            return None

    client = TelegramBridgeClient(
        "https://bridge.example.test",
        SECRET,
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(
                200,
                stream=OversizedStream(),
                headers={"content-type": "application/json"},
            )
        ),
    )
    with pytest.raises(TelegramBridgeError, match="exceeded the allowed size"):
        await client.pull()
    await client.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body",
    [
        b'{"job":null,"job":null}',
        b'{"job":NaN}',
        b'{"job":Infinity}',
    ],
)
async def test_pull_rejects_ambiguous_or_nonstandard_json(body):
    client = TelegramBridgeClient(
        "https://bridge.example.test",
        SECRET,
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(
                200,
                content=body,
                headers={"content-type": "application/json"},
            )
        ),
    )
    with pytest.raises(TelegramBridgeError, match="invalid response"):
        await client.pull()
    await client.close()



@pytest.mark.asyncio
async def test_pull_rejects_unreasonably_long_content_length_header():
    client = TelegramBridgeClient(
        "https://bridge.example.test",
        SECRET,
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(
                200,
                content=b'{"job":null}',
                headers={
                    "content-type": "application/json",
                    "content-length": "9" * 5000,
                },
            )
        ),
    )
    with pytest.raises(TelegramBridgeError, match="exceeded the allowed size"):
        await client.pull()
    await client.close()



@pytest.mark.asyncio
async def test_pull_rejects_compressed_response_before_any_decompression():
    class CompressedStream(httpx.AsyncByteStream):
        def __init__(self):
            self.consumed = False

        async def __aiter__(self):
            self.consumed = True
            yield b"compressed response body"

        async def aclose(self):
            return None

    stream = CompressedStream()
    client = TelegramBridgeClient(
        "https://bridge.example.test",
        SECRET,
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(
                200,
                stream=stream,
                headers={
                    "content-type": "application/json",
                    "content-encoding": "gzip",
                },
            )
        ),
    )
    with pytest.raises(TelegramBridgeError, match="invalid response"):
        await client.pull()
    assert stream.consumed is False
    await client.close()

@pytest.mark.asyncio
async def test_complete_rejects_replies_over_telegram_utf16_limit():
    job = TelegramBridgeClient._parse_job(_job_payload())
    client = TelegramBridgeClient(
        "https://bridge.example.test",
        SECRET,
        transport=httpx.MockTransport(
            lambda _request: pytest.fail("oversized replies must fail before HTTP")
        ),
    )

    with pytest.raises(ValueError, match="UTF-16"):
        await client.complete(job, "😀" * 2001)

    await client.close()


@pytest.mark.asyncio
async def test_python_client_matches_shared_worker_hmac_contract_vector(monkeypatch):
    fixture_path = (
        Path(__file__).resolve().parents[1]
        / "cloudflare"
        / "telegram-edge"
        / "test"
        / "fixtures"
        / "bridge-hmac-v1.json"
    )
    vector = json.loads(fixture_path.read_text(encoding="utf-8"))
    captured = []

    monkeypatch.setattr(
        bridge_module.time,
        "time",
        lambda: int(vector["timestamp"]),
    )
    monkeypatch.setattr(
        bridge_module.secrets,
        "token_urlsafe",
        lambda _length: vector["nonce"],
    )

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, json={"job": None})

    client = TelegramBridgeClient(
        "https://bridge.example.test",
        vector["secret"],
        transport=httpx.MockTransport(handler),
    )
    try:
        assert await client.pull() is None
    finally:
        await client.close()

    assert len(captured) == 1
    request = captured[0]
    body = request.read()
    assert body == vector["body"].encode("utf-8")
    assert hashlib.sha256(body).hexdigest() == vector["body_sha256"]
    assert request.method == vector["method"]
    assert request.url.path == vector["path"]
    assert request.headers["X-Bridge-Timestamp"] == vector["timestamp"]
    assert request.headers["X-Bridge-Nonce"] == vector["nonce"]
    assert request.headers["X-Bridge-Signature"] == vector["signature"]

