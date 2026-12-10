import hashlib
import hmac
import json
import re
import struct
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
    _MAX_BRIDGE_FILE_BYTES,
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
async def test_pull_sends_only_validated_non_secret_hub_status_metadata():
    calls = []

    async def status_provider():
        return {
            "status": "authenticated",
            "scopes": ["tasks:read", "status:read"],
            "checked_at": int(time.time()),
        }

    def handler(request: httpx.Request) -> httpx.Response:
        body = _assert_signature(request)
        calls.append(json.loads(body))
        return httpx.Response(200, json={"job": None})

    client = TelegramBridgeClient(
        "https://bridge.example.test",
        SECRET,
        transport=httpx.MockTransport(handler),
        status_provider=status_provider,
    )
    try:
        assert await client.pull() is None
    finally:
        await client.close()

    assert len(calls) == 1
    assert set(calls[0]) == {"hub_status"}
    assert calls[0]["hub_status"]["status"] == "authenticated"
    assert calls[0]["hub_status"]["scopes"] == ["status:read", "tasks:read"]
    assert isinstance(calls[0]["hub_status"]["checked_at"], int)
    assert "access_token" not in json.dumps(calls[0])
    assert "refresh_token" not in json.dumps(calls[0])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status",
    [
        {"status": "authenticated", "scopes": ["tasks:read"], "checked_at": 1},
        {"status": "authenticated", "scopes": ["status:read", "unknown:scope"], "checked_at": 1},
        {"status": "not_paired", "scopes": ["status:read"], "checked_at": 1},
        {"status": ["authenticated"], "scopes": [], "checked_at": 1},
        {"status": "disabled", "scopes": [], "checked_at": True},
        {"status": "disabled", "scopes": [], "checked_at": 1, "extra": "not-allowed"},
    ],
)
async def test_pull_rejects_invalid_hub_status_metadata_before_network(status):
    calls = []

    async def status_provider():
        return status

    client = TelegramBridgeClient(
        "https://bridge.example.test",
        SECRET,
        transport=httpx.MockTransport(
            lambda request: calls.append(request) or httpx.Response(200, json={"job": None})
        ),
        status_provider=status_provider,
    )
    try:
        with pytest.raises(TelegramBridgeError, match="Hub status metadata is invalid"):
            await client.pull()
    finally:
        await client.close()
    assert calls == []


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



def _signed_file_response(body: bytes, request: httpx.Request) -> httpx.Response:
    timestamp = str(int(time.time()))
    nonce = request.headers["X-Bridge-Nonce"]
    digest = hashlib.sha256(body).hexdigest()
    message = "\n".join((
        timestamp,
        nonce,
        "RESPONSE",
        "POST",
        "/bridge/download",
        "200",
        "application/octet-stream",
        digest,
    )).encode()
    signature = hmac.new(SECRET.encode(), message, hashlib.sha256).hexdigest()
    return httpx.Response(
        200,
        content=body,
        headers={
            "content-type": "application/octet-stream",
            "content-length": str(len(body)),
            "cache-control": "no-store",
            "X-Bridge-Response-Timestamp": timestamp,
            "X-Bridge-Response-Nonce": nonce,
            "X-Bridge-Response-SHA256": digest,
            "X-Bridge-Response-Signature": signature,
        },
    )


def _file_job() -> BridgeJob:
    payload = _job_payload()
    payload["payload"] = {
        "command": "file",
        "file_id": "opaque-telegram-file-id",
        "file_size": 1024,
        "caption": "/ocr",
        "media_kind": "document",
    }
    return TelegramBridgeClient._parse_job(payload)


@pytest.mark.asyncio
async def test_renew_signs_the_exact_job_lease():
    job = _file_job()
    captured = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        _assert_signature(request)
        return httpx.Response(200, json={"ok": True})

    client = TelegramBridgeClient(
        "https://bridge.example.test",
        SECRET,
        transport=httpx.MockTransport(handler),
    )
    await client.renew(job)
    assert captured[0].url.path == "/bridge/renew"
    assert json.loads(captured[0].read()) == {
        "job_id": job.job_id,
        "lease_token": job.lease_token,
    }
    await client.close()


@pytest.mark.asyncio
async def test_download_file_verifies_signed_binary_response_and_raw_request_body():
    job = _file_job()
    document = b"%PDF-1.7\nsmall-pdf-payload"
    captured = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        payload = json.loads(_assert_signature(request))
        assert request.url.path == "/bridge/download"
        assert payload == {"job_id": job.job_id, "lease_token": job.lease_token}
        assert request.headers["Accept-Encoding"] == "identity"
        return _signed_file_response(document, request)

    client = TelegramBridgeClient(
        "https://bridge.example.test",
        SECRET,
        transport=httpx.MockTransport(handler),
    )
    assert await client.download_file(job) == document
    assert len(captured) == 1
    await client.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "header_name, value, expected_error",
    [
        ("X-Bridge-Response-Signature", "0" * 64, "signature"),
        ("X-Bridge-Response-SHA256", "0" * 64, "digest"),
        ("X-Bridge-Response-Nonce", "different-response-nonce-000", "signature"),
    ],
)
async def test_download_file_rejects_tampered_signature_digest_and_nonce(
    header_name, value, expected_error
):
    job = _file_job()
    document = b"%PDF-1.7\\nsmall-pdf-payload"

    def handler(request: httpx.Request) -> httpx.Response:
        response = _signed_file_response(document, request)
        headers = httpx.Headers(response.headers)
        headers[header_name] = value
        return httpx.Response(200, content=document, headers=headers)

    client = TelegramBridgeClient(
        "https://bridge.example.test",
        SECRET,
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(TelegramBridgeError, match=expected_error):
        await client.download_file(job)
    await client.close()


@pytest.mark.asyncio
async def test_download_file_rejects_oversized_and_compressed_responses():
    job = _file_job()

    def oversized(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=b"x",
            headers={
                "content-type": "application/octet-stream",
                "content-length": str(_MAX_BRIDGE_FILE_BYTES + 1),
            },
        )

    client = TelegramBridgeClient(
        "https://bridge.example.test",
        SECRET,
        transport=httpx.MockTransport(oversized),
    )
    with pytest.raises(TelegramBridgeError, match="allowed size"):
        await client.download_file(job)
    await client.close()

    class CompressedPayload(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b"payload"

        async def aclose(self) -> None:
            return None

    def compressed(request: httpx.Request) -> httpx.Response:
        response = _signed_file_response(b"payload", request)
        headers = httpx.Headers(response.headers)
        headers["content-encoding"] = "gzip"
        return httpx.Response(200, stream=CompressedPayload(), headers=headers)

    client = TelegramBridgeClient(
        "https://bridge.example.test",
        SECRET,
        transport=httpx.MockTransport(compressed),
    )
    with pytest.raises(TelegramBridgeError, match="invalid file response"):
        await client.download_file(job)
    await client.close()


@pytest.mark.asyncio
async def test_deliver_document_signs_full_binary_frame_and_accepts_receipt():
    job = _file_job()
    document = b"%PDF-1.7\nsmall-pdf-payload"
    captured = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        body = _assert_signature(request)
        assert request.url.path == "/bridge/deliver"
        assert request.headers["content-type"] == "application/octet-stream"
        header_size = struct.unpack(">I", body[:4])[0]
        metadata = json.loads(body[4:4 + header_size])
        content = body[4 + header_size:]
        assert content == document
        assert metadata == {
            "caption": "نسخهٔ فشرده",
            "filename": "compressed-1.pdf",
            "job_id": job.job_id,
            "lease_token": job.lease_token,
            "sha256": hashlib.sha256(document).hexdigest(),
        }
        return httpx.Response(200, json={
            "ok": True,
            "already_delivered": False,
            "sha256": hashlib.sha256(document).hexdigest(),
        })

    client = TelegramBridgeClient(
        "https://bridge.example.test",
        SECRET,
        transport=httpx.MockTransport(handler),
    )
    assert await client.deliver_document(
        job,
        document,
        filename="compressed-1.pdf",
        caption="نسخهٔ فشرده",
    ) is True
    assert len(captured) == 1
    await client.close()


@pytest.mark.asyncio
async def test_deliver_document_treats_existing_receipt_as_already_delivered():
    job = _file_job()
    document = b"%PDF-1.7\nsmall-pdf-payload"

    client = TelegramBridgeClient(
        "https://bridge.example.test",
        SECRET,
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(200, json={
                "ok": True,
                "already_delivered": True,
                "sha256": hashlib.sha256(document).hexdigest(),
            })
        ),
    )
    assert await client.deliver_document(
        job,
        document,
        filename="compressed-1.pdf",
        caption="نسخهٔ فشرده",
    ) is False
    await client.close()


@pytest.mark.asyncio
async def test_deliver_document_rejects_invalid_filename_and_size_before_network():
    job = _file_job()
    client = TelegramBridgeClient(
        "https://bridge.example.test",
        SECRET,
        transport=httpx.MockTransport(
            lambda _request: pytest.fail("invalid output must fail before HTTP")
        ),
    )
    with pytest.raises(ValueError, match="filename"):
        await client.deliver_document(
            job,
            b"%PDF-1.7",
            filename="../file.pdf",
            caption="output",
        )
    with pytest.raises(ValueError, match="20 MB"):
        await client.deliver_document(
            job,
            b"x" * (_MAX_BRIDGE_FILE_BYTES + 1),
            filename="file.pdf",
            caption="output",
        )
    await client.close()


@pytest.mark.asyncio
async def test_deliver_document_rejects_receipt_for_different_file_digest():
    job = _file_job()
    document = b"%PDF-1.7\\nsmall-pdf-payload"
    client = TelegramBridgeClient(
        "https://bridge.example.test",
        SECRET,
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(200, json={
                "ok": True,
                "already_delivered": True,
                "sha256": "0" * 64,
            })
        ),
    )
    with pytest.raises(TelegramBridgeError, match="invalid file delivery receipt"):
        await client.deliver_document(
            job,
            document,
            filename="compressed-1.pdf",
            caption="نسخهٔ فشرده",
        )
    await client.close()


def test_job_parser_preserves_durable_file_output_receipts():
    payload = _job_payload()
    digest = hashlib.sha256(b"already-sent-file").hexdigest()
    payload["file_output_delivered"] = True
    payload["file_output_sha256"] = digest
    job = TelegramBridgeClient._parse_job(payload)
    assert job.file_output_delivered is True
    assert job.file_output_sha256 == digest


@pytest.mark.parametrize(
    "delivered,digest",
    [
        (True, None),
        (True, "invalid"),
        (False, "0" * 64),
        (None, None),
    ],
)
def test_job_parser_rejects_inconsistent_file_output_receipt_fields(delivered, digest):
    payload = _job_payload()
    payload["file_output_delivered"] = delivered
    payload["file_output_sha256"] = digest
    with pytest.raises(TelegramBridgeError, match="invalid job"):
        TelegramBridgeClient._parse_job(payload)


@pytest.mark.asyncio
async def test_deliver_document_accepts_signature_checked_wav_output():
    job = _file_job()
    document = bytes.fromhex(
        "524946462400000057415645666d74201000000001000200803e0000007d0000"
        "040010006461746100000000"
    )
    client = TelegramBridgeClient(
        "https://bridge.example.test",
        SECRET,
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json={
                "ok": True,
                "already_delivered": False,
                "sha256": hashlib.sha256(document).hexdigest(),
            })
        ),
    )
    assert await client.deliver_document(
        job,
        document,
        filename="spatial-1.wav",
        caption="نسخهٔ Stereo فضایی · WAV",
    ) is True
    await client.close()
