"""Authenticated client for the Cloudflare Telegram edge job bridge."""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import re
import secrets
import struct
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from urllib.parse import urlsplit
from uuid import UUID

import httpx


_MAX_REPLY_LENGTH = 3900
_MAX_RESPONSE_BYTES = 64 * 1024
_MAX_BRIDGE_FILE_BYTES = 20_000_000
_MAX_BRIDGE_FRAME_HEADER_BYTES = 16 * 1024
_NONCE_PATTERN = re.compile(r"^[A-Za-z0-9_-]{20,80}$")
_LEASE_PATTERN = re.compile(r"^[a-f0-9]{64}$")
_HUB_STATUS_VALUES = frozenset({"authenticated", "not_paired", "disabled", "unavailable", "scope_missing"})
_HUB_SCOPES = frozenset({
    "status:read", "tools:read", "models:read", "tasks:read", "tasks:result",
    "tasks:create", "tasks:cancel", "tasks:manage", "memory:search", "memory:write",
    "context:assemble", "video:read", "video:write", "video:analyze", "video:render", "video:cancel",
})


def _validated_hub_status(value: object) -> dict[str, object]:
    if not isinstance(value, dict) or set(value) != {"status", "scopes", "checked_at"}:
        raise TelegramBridgeError("Hub status metadata is invalid")
    status = value.get("status")
    scopes = value.get("scopes")
    checked_at = value.get("checked_at")
    if not isinstance(status, str) or status not in _HUB_STATUS_VALUES:
        raise TelegramBridgeError("Hub status metadata is invalid")
    if (
        not isinstance(scopes, list) or len(scopes) > len(_HUB_SCOPES)
        or any(not isinstance(scope, str) or scope not in _HUB_SCOPES for scope in scopes)
        or len(set(scopes)) != len(scopes)
        or (status == "authenticated" and "status:read" not in scopes)
        or (status != "authenticated" and scopes)
    ):
        raise TelegramBridgeError("Hub status metadata is invalid")
    if type(checked_at) is not int or checked_at < 1:
        raise TelegramBridgeError("Hub status metadata is invalid")
    return {"status": status, "scopes": sorted(scopes), "checked_at": checked_at}


class TelegramBridgeError(RuntimeError):
    """Sanitized bridge transport or protocol failure."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True, slots=True)
class BridgeJob:
    """One leased owner job returned by the edge queue."""

    job_id: str
    chat_id: int
    telegram_user_id: int
    payload: dict[str, object]
    attempts: int
    lease_token: str
    file_output_delivered: bool = False
    file_output_sha256: str | None = None


def _positive_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _serialize_payload(payload: dict[str, object]) -> bytes:
    if not isinstance(payload, dict):
        raise TypeError("Bridge payload must be an object")
    try:
        return json.dumps(
            payload,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise ValueError("Bridge payload is not valid JSON") from exc


def _unique_json_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Reject duplicate keys at every level instead of silently keeping the last value."""
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON object key")
        result[key] = value
    return result


def _reject_json_constant(value: str) -> None:
    """Reject JavaScript-only NaN/Infinity tokens that are not valid JSON."""
    raise ValueError("Non-standard JSON constant")


class TelegramBridgeClient:
    """Sign and send the exact request format accepted by the edge Worker.

    Signature input: timestamp, nonce, HTTP method, URL path, and SHA-256
    digest of the exact UTF-8 request body, separated by newline characters.
    """

    def __init__(
        self,
        base_url: str,
        shared_secret: str,
        *,
        timeout_seconds: float = 8.0,
        transport: httpx.AsyncBaseTransport | None = None,
        status_provider: Callable[[], Awaitable[dict[str, object]]] | None = None,
    ) -> None:
        parsed = urlsplit(base_url)
        is_loopback = parsed.hostname in {"127.0.0.1", "localhost", "::1"}
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
            or parsed.path not in {"", "/"}
            or (parsed.scheme != "https" and not is_loopback)
        ):
            raise ValueError("Bridge URL must be HTTPS; HTTP is allowed only for loopback tests")
        if not isinstance(shared_secret, str) or len(shared_secret) < 32:
            raise ValueError("Bridge shared secret must contain at least 32 characters")
        if (
            not isinstance(timeout_seconds, (int, float))
            or isinstance(timeout_seconds, bool)
            or not (3 <= timeout_seconds <= 30)
            or not math.isfinite(timeout_seconds)
        ):
            raise ValueError("Bridge timeout must be between 3 and 30 seconds")

        if status_provider is not None and not callable(status_provider):
            raise ValueError("Bridge status provider must be callable")
        self._status_provider = status_provider
        self._secret = shared_secret.encode("utf-8")
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/") + "/",
            timeout=httpx.Timeout(timeout_seconds),
            follow_redirects=False,
            transport=transport,
        )

    def _headers(self, method: str, path: str, body: bytes) -> dict[str, str]:
        timestamp = str(int(time.time()))
        nonce = secrets.token_urlsafe(24)
        body_hash = hashlib.sha256(body).hexdigest()
        signed_message = "\n".join(
            (timestamp, nonce, method, path, body_hash)
        ).encode("utf-8")
        signature = hmac.new(self._secret, signed_message, hashlib.sha256).hexdigest()
        return {
            "content-type": "application/json",
            "X-Bridge-Timestamp": timestamp,
            "X-Bridge-Nonce": nonce,
            "X-Bridge-Signature": signature,
        }

    @staticmethod
    async def _decode_response(response: httpx.Response) -> dict[str, object]:
        """Read a strict JSON response under a hard decoded-byte limit."""
        media_type = (
            response.headers.get("content-type", "")
            .split(";", 1)[0]
            .strip()
            .lower()
        )
        if media_type != "application/json":
            raise TelegramBridgeError("Telegram bridge returned an invalid response")

        content_encoding = response.headers.get("content-encoding", "identity").strip().lower()
        if content_encoding not in {"", "identity"}:
            raise TelegramBridgeError("Telegram bridge returned an invalid response")

        content_length = response.headers.get("content-length")
        if content_length is not None and (
            not content_length.isascii()
            or not content_length.isdecimal()
            or len(content_length) > len(str(_MAX_RESPONSE_BYTES))
            or int(content_length) > _MAX_RESPONSE_BYTES
        ):
            raise TelegramBridgeError("Telegram bridge response exceeded the allowed size")

        chunks: list[bytes] = []
        total_bytes = 0
        try:
            if response.is_stream_consumed:
                buffered = response.content
                total_bytes = len(buffered)
                if total_bytes > _MAX_RESPONSE_BYTES:
                    raise TelegramBridgeError(
                        "Telegram bridge response exceeded the allowed size"
                    )
                chunks.append(buffered)
            else:
                async for chunk in response.aiter_raw():
                    total_bytes += len(chunk)
                    if total_bytes > _MAX_RESPONSE_BYTES:
                        raise TelegramBridgeError(
                            "Telegram bridge response exceeded the allowed size"
                        )
                    chunks.append(chunk)
            result = json.loads(
                b"".join(chunks).decode("utf-8"),
                object_pairs_hook=_unique_json_object,
                parse_constant=_reject_json_constant,
            )
        except TelegramBridgeError:
            raise
        except (UnicodeDecodeError, ValueError, RecursionError):
            raise TelegramBridgeError("Telegram bridge returned an invalid response") from None
        if not isinstance(result, dict):
            raise TelegramBridgeError("Telegram bridge returned an invalid response")
        return result

    async def _post(self, path: str, payload: dict[str, object]) -> dict[str, object]:
        body = _serialize_payload(payload)
        try:
            request_headers = self._headers("POST", "/" + path.lstrip("/"), body)
            request_headers["Accept-Encoding"] = "identity"
            async with self._client.stream(
                "POST",
                path,
                content=body,
                headers=request_headers,
            ) as response:
                response.raise_for_status()
                result = await self._decode_response(response)
        except httpx.HTTPStatusError as exc:
            raise TelegramBridgeError(
                "Telegram bridge rejected the request",
                status_code=exc.response.status_code,
            ) from None
        except httpx.HTTPError:
            raise TelegramBridgeError("Telegram bridge request failed") from None
        if "error" in result:
            raise TelegramBridgeError("Telegram bridge returned an error response")
        return result

    @staticmethod
    def _parse_job(value: object) -> BridgeJob | None:
        if value is None:
            return None
        if not isinstance(value, dict):
            raise TelegramBridgeError("Telegram bridge returned an invalid job")
        job_id = value.get("job_id")
        try:
            normalized_job_id = str(UUID(job_id)) if isinstance(job_id, str) else ""
        except ValueError:
            normalized_job_id = ""
        chat_id = value.get("chat_id")
        user_id = value.get("telegram_user_id")
        payload = value.get("payload")
        attempts = value.get("attempts")
        lease_token = value.get("lease_token")
        file_output_delivered = value.get("file_output_delivered", False)
        file_output_sha256 = value.get("file_output_sha256")
        if (
            not normalized_job_id
            or not _positive_int(chat_id)
            or not _positive_int(user_id)
            or not isinstance(payload, dict)
            or not _positive_int(attempts)
            or not isinstance(lease_token, str)
            or not _LEASE_PATTERN.fullmatch(lease_token)
            or type(file_output_delivered) is not bool
            or (
                file_output_sha256 is not None
                and (
                    not isinstance(file_output_sha256, str)
                    or not re.fullmatch(r"[a-f0-9]{64}", file_output_sha256)
                )
            )
            or (file_output_delivered and file_output_sha256 is None)
            or (not file_output_delivered and file_output_sha256 is not None)
        ):
            raise TelegramBridgeError("Telegram bridge returned an invalid job")
        return BridgeJob(
            job_id=normalized_job_id,
            chat_id=chat_id,
            telegram_user_id=user_id,
            payload=payload,
            attempts=attempts,
            lease_token=lease_token,
            file_output_delivered=file_output_delivered,
            file_output_sha256=file_output_sha256,
        )

    async def pull(self) -> BridgeJob | None:
        """Claim one job; return None when the durable queue is empty."""
        payload: dict[str, object] = {}
        if self._status_provider is not None:
            try:
                payload["hub_status"] = _validated_hub_status(await self._status_provider())
            except TelegramBridgeError:
                raise
            except Exception:
                # Hub status must never prevent the independent Telegram queue from being consumed.
                payload["hub_status"] = {
                    "status": "unavailable", "scopes": [], "checked_at": int(time.time())
                }
        result = await self._post("/bridge/pull", payload)
        if set(result) != {"job"}:
            raise TelegramBridgeError("Telegram bridge returned an invalid pull response")
        return self._parse_job(result["job"])

    async def complete(self, job: BridgeJob, reply: str) -> None:
        """Deliver a reply only while the exact job lease remains valid."""
        if not isinstance(job, BridgeJob):
            raise TypeError("A BridgeJob is required")
        if not isinstance(reply, str) or not reply.strip():
            raise ValueError("Bridge reply must contain 1 to 3900 Telegram UTF-16 units")
        try:
            reply_units = len(reply.encode("utf-16-le")) // 2
        except UnicodeEncodeError as exc:
            raise ValueError("Bridge reply must contain valid Unicode text") from exc
        if reply_units > _MAX_REPLY_LENGTH:
            raise ValueError("Bridge reply must contain 1 to 3900 Telegram UTF-16 units")
        await self._post(
            "/bridge/complete",
            {
                "job_id": job.job_id,
                "lease_token": job.lease_token,
                "reply": reply,
            },
        )

    async def renew(self, job: BridgeJob) -> None:
        """Extend an active job lease while bounded local processing is in progress."""
        if not isinstance(job, BridgeJob):
            raise TypeError("A BridgeJob is required")
        result = await self._post(
            "/bridge/renew",
            {"job_id": job.job_id, "lease_token": job.lease_token},
        )
        if set(result) != {"ok"} or result.get("ok") is not True:
            raise TelegramBridgeError("Telegram bridge rejected lease renewal")

    async def download_file(self, job: BridgeJob) -> bytes:
        """Download the queued owner's file over a signed, bounded binary response."""
        if not isinstance(job, BridgeJob):
            raise TypeError("A BridgeJob is required")
        if job.payload.get("command") != "file":
            raise ValueError("Bridge job is not a file-processing request")

        body = _serialize_payload({
            "job_id": job.job_id,
            "lease_token": job.lease_token,
        })
        path = "/bridge/download"
        headers = self._headers("POST", path, body)
        headers["content-type"] = "application/json"
        headers["Accept-Encoding"] = "identity"
        try:
            async with self._client.stream(
                "POST",
                path,
                content=body,
                headers=headers,
                timeout=httpx.Timeout(30),
            ) as response:
                if response.status_code != 200:
                    raise TelegramBridgeError(
                        "Telegram bridge rejected the file download",
                        status_code=response.status_code,
                    )
                media_type = (
                    response.headers.get("content-type", "")
                    .split(";", 1)[0]
                    .strip()
                    .lower()
                )
                content_encoding = response.headers.get(
                    "content-encoding", "identity"
                ).strip().lower()
                content_length = response.headers.get("content-length")
                if media_type != "application/octet-stream" or content_encoding not in {"", "identity"}:
                    raise TelegramBridgeError("Telegram bridge returned an invalid file response")
                if content_length is not None and (
                    not content_length.isascii()
                    or not content_length.isdecimal()
                    or len(content_length) > len(str(_MAX_BRIDGE_FILE_BYTES))
                    or int(content_length) > _MAX_BRIDGE_FILE_BYTES
                ):
                    raise TelegramBridgeError("Telegram bridge file exceeded the allowed size")

                chunks: list[bytes] = []
                total_bytes = 0
                if response.is_stream_consumed:
                    buffered = response.content
                    total_bytes = len(buffered)
                    if total_bytes > _MAX_BRIDGE_FILE_BYTES:
                        raise TelegramBridgeError(
                            "Telegram bridge file exceeded the allowed size"
                        )
                    chunks.append(buffered)
                else:
                    async for chunk in response.aiter_raw():
                        total_bytes += len(chunk)
                        if total_bytes > _MAX_BRIDGE_FILE_BYTES:
                            raise TelegramBridgeError(
                                "Telegram bridge file exceeded the allowed size"
                            )
                        chunks.append(chunk)
                document = b"".join(chunks)
                if not document:
                    raise TelegramBridgeError("Telegram bridge returned an empty file")
                if content_length is not None and total_bytes != int(content_length):
                    raise TelegramBridgeError("Telegram bridge file length was inconsistent")

                timestamp = response.headers.get("X-Bridge-Response-Timestamp", "")
                response_nonce = response.headers.get("X-Bridge-Response-Nonce", "")
                response_digest = response.headers.get("X-Bridge-Response-SHA256", "")
                signature = response.headers.get("X-Bridge-Response-Signature", "")
                expected_nonce = headers["X-Bridge-Nonce"]
                if (
                    not timestamp.isascii()
                    or not re.fullmatch(r"\d{10}", timestamp)
                    or abs(int(time.time()) - int(timestamp)) > 60
                    or response_nonce != expected_nonce
                    or not _NONCE_PATTERN.fullmatch(response_nonce)
                    or not re.fullmatch(r"[a-f0-9]{64}", response_digest)
                    or not re.fullmatch(r"[a-f0-9]{64}", signature)
                ):
                    raise TelegramBridgeError("Telegram bridge file signature is invalid")

                actual_digest = hashlib.sha256(document).hexdigest()
                if not hmac.compare_digest(actual_digest, response_digest):
                    raise TelegramBridgeError("Telegram bridge file digest is invalid")
                signed_message = "\n".join((
                    timestamp,
                    response_nonce,
                    "RESPONSE",
                    "POST",
                    path,
                    "200",
                    "application/octet-stream",
                    actual_digest,
                )).encode("utf-8")
                expected_signature = hmac.new(
                    self._secret,
                    signed_message,
                    hashlib.sha256,
                ).hexdigest()
                if not hmac.compare_digest(expected_signature, signature):
                    raise TelegramBridgeError("Telegram bridge file signature is invalid")
                return document
        except TelegramBridgeError:
            raise
        except httpx.HTTPError:
            raise TelegramBridgeError("Telegram bridge file download failed") from None

    async def deliver_document(
        self,
        job: BridgeJob,
        document: bytes,
        *,
        filename: str,
        caption: str,
    ) -> bool:
        """Send one bounded processor output through the edge using a job-bound binary frame.

        Returns False when the exact job already has a durable output receipt. The
        Worker never sends a second document for the same leased job.
        """
        if not isinstance(job, BridgeJob):
            raise TypeError("A BridgeJob is required")
        if not isinstance(document, bytes) or not 1 <= len(document) <= _MAX_BRIDGE_FILE_BYTES:
            raise ValueError("Bridge output must be a non-empty file under 20 MB")
        if (
            not isinstance(filename, str)
            or not re.fullmatch(
                r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.(?:zip|pdf|png|jpe?g|webp|wav)",
                filename,
                re.IGNORECASE,
            )
        ):
            raise ValueError("Bridge output filename is invalid")
        if not isinstance(caption, str):
            raise ValueError("Bridge output caption is invalid")
        try:
            caption_units = len(caption.encode("utf-16-le")) // 2
        except UnicodeEncodeError as exc:
            raise ValueError("Bridge output caption is invalid") from exc
        if caption_units > 1024:
            raise ValueError("Bridge output caption is too long")

        digest = hashlib.sha256(document).hexdigest()
        metadata = _serialize_payload({
            "caption": caption,
            "filename": filename,
            "job_id": job.job_id,
            "lease_token": job.lease_token,
            "sha256": digest,
        })
        if len(metadata) > _MAX_BRIDGE_FRAME_HEADER_BYTES:
            raise ValueError("Bridge output metadata exceeds its size limit")
        body = struct.pack(">I", len(metadata)) + metadata + document
        path = "/bridge/deliver"
        headers = self._headers("POST", path, body)
        headers["content-type"] = "application/octet-stream"
        headers["Accept-Encoding"] = "identity"
        try:
            async with self._client.stream(
                "POST",
                path,
                content=body,
                headers=headers,
                timeout=httpx.Timeout(30),
            ) as response:
                response.raise_for_status()
                result = await self._decode_response(response)
        except httpx.HTTPStatusError as exc:
            raise TelegramBridgeError(
                "Telegram bridge rejected file delivery",
                status_code=exc.response.status_code,
            ) from None
        except httpx.HTTPError:
            raise TelegramBridgeError("Telegram bridge file delivery failed") from None
        if set(result) != {"ok", "already_delivered", "sha256"} or result.get("ok") is not True:
            raise TelegramBridgeError("Telegram bridge returned an invalid file delivery receipt")
        already_delivered = result.get("already_delivered")
        receipt_digest = result.get("sha256")
        if type(already_delivered) is not bool:
            raise TelegramBridgeError("Telegram bridge returned an invalid file delivery receipt")
        if (
            not isinstance(receipt_digest, str)
            or not re.fullmatch(r"[a-f0-9]{64}", receipt_digest)
            or not hmac.compare_digest(receipt_digest, digest)
        ):
            raise TelegramBridgeError("Telegram bridge returned an invalid file delivery receipt")
        return not already_delivered

    async def close(self) -> None:
        await self._client.aclose()
