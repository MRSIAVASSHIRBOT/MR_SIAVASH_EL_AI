"""Small, secret-safe asynchronous Telegram Bot API client."""

from __future__ import annotations

import re
from typing import Any

import httpx


MAX_TELEGRAM_PHOTO_BYTES = 10_000_000
MAX_TELEGRAM_VIDEO_BYTES = 48_000_000
MAX_TELEGRAM_DOCUMENT_BYTES = 48_000_000
MAX_TELEGRAM_DOWNLOAD_BYTES = 20_000_000


MAX_TELEGRAM_RETRY_AFTER_SECONDS = 7 * 24 * 60 * 60
TELEGRAM_BUSINESS_UPDATE_TYPES = (
    "business_connection",
    "business_message",
    "edited_business_message",
    "deleted_business_messages",
)


class TelegramAPIError(RuntimeError):
    """Sanitized Telegram API failure; never contains token or response body."""

    def __init__(
        self,
        message: str,
        *,
        retry_after_seconds: int | None = None,
        definitely_not_sent: bool = False,
    ) -> None:
        super().__init__(message)
        self.retry_after_seconds = (
            retry_after_seconds
            if type(retry_after_seconds) is int
            and 1 <= retry_after_seconds <= MAX_TELEGRAM_RETRY_AFTER_SECONDS
            else None
        )
        self.definitely_not_sent = definitely_not_sent is True


def _decode_telegram_response(response: httpx.Response, *, operation_error: str) -> Any:
    """Decode a Bot API response without retaining request URLs or response bodies."""
    try:
        data = response.json()
    except ValueError:
        data = None

    error_code = data.get("error_code") if isinstance(data, dict) else None
    rate_limited = response.status_code == 429 or (
        type(error_code) is int and error_code == 429
    )
    if rate_limited:
        parameters = data.get("parameters") if isinstance(data, dict) else None
        retry_after = (
            parameters.get("retry_after") if isinstance(parameters, dict) else None
        )
        raise TelegramAPIError(
            "Telegram API rate limit exceeded",
            retry_after_seconds=retry_after,
            definitely_not_sent=True,
        ) from None

    if response.is_error:
        raise TelegramAPIError(operation_error) from None
    if not isinstance(data, dict) or data.get("ok") is not True:
        raise TelegramAPIError("Telegram API rejected the request") from None
    return data.get("result")


def _utf16_length(value: str) -> int:
    """Return the UTF-16 code-unit count used by Telegram message limits.

    Telegram text is Unicode. Reject unpaired surrogate code points before any
    request is sent so callers get a stable validation error rather than a raw
    UnicodeEncodeError from the transport layer.
    """
    try:
        return len(value.encode("utf-16-le")) // 2
    except UnicodeEncodeError as exc:
        raise ValueError("Telegram text contains invalid Unicode") from exc


def split_telegram_message(text: str, *, max_units: int = 4096) -> list[str]:
    """Split text into Telegram-safe chunks without dropping or duplicating content."""
    if not isinstance(text, str):
        raise TypeError("Telegram message text must be a string")
    if isinstance(max_units, bool) or not isinstance(max_units, int) or max_units < 1:
        raise ValueError("Telegram message limit must be a positive integer")
    if not text:
        return []
    _utf16_length(text)  # Validate Unicode before chunking.

    chunks: list[str] = []
    start = 0
    while start < len(text):
        units = 0
        end = start
        last_whitespace_boundary: int | None = None
        while end < len(text):
            width = 2 if ord(text[end]) > 0xFFFF else 1
            if units + width > max_units:
                break
            units += width
            if text[end].isspace():
                last_whitespace_boundary = end + 1
            end += 1

        if end == start:
            raise ValueError("Telegram message limit is too small for the next character")
        if end < len(text) and last_whitespace_boundary is not None:
            if last_whitespace_boundary > start:
                end = last_whitespace_boundary

        chunks.append(text[start:end])
        start = end

    return chunks


class TelegramBotAPI:
    def __init__(
        self,
        token: str,
        *,
        timeout_seconds: int = 35,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]{10,}", token):
            raise ValueError("Telegram bot token is missing or malformed")
        self._client = httpx.AsyncClient(
            base_url=f"https://api.telegram.org/bot{token}/",
            timeout=httpx.Timeout(timeout_seconds),
            transport=transport,
            follow_redirects=False,
        )
        self._file_client = httpx.AsyncClient(
            base_url=f"https://api.telegram.org/file/bot{token}/",
            timeout=httpx.Timeout(timeout_seconds),
            transport=transport,
            follow_redirects=False,
        )

    async def call(self, method: str, payload: dict[str, Any]) -> Any:
        if not method.isascii() or not method.replace("_", "").isalnum():
            raise ValueError("Invalid Telegram API method")
        try:
            response = await self._client.post(method, json=payload)
        except httpx.HTTPError:
            # HTTPX exceptions retain a request URL containing the bot token.
            raise TelegramAPIError("Telegram API request failed") from None
        return _decode_telegram_response(
            response,
            operation_error="Telegram API request failed",
        )

    async def get_updates(
        self,
        *,
        offset: int | None,
        timeout: int,
        include_business_updates: bool = False,
        include_callback_queries: bool = False,
        include_inline_queries: bool = False,
    ) -> list[dict[str, Any]]:
        if type(include_business_updates) is not bool:
            raise ValueError("Telegram Business update selection must be a boolean")
        if type(include_callback_queries) is not bool:
            raise ValueError("Telegram callback update selection must be a boolean")
        if type(include_inline_queries) is not bool:
            raise ValueError("Telegram inline query selection must be a boolean")
        allowed_updates = ["message"]
        if include_inline_queries:
            allowed_updates.append("inline_query")
        if include_callback_queries:
            allowed_updates.append("callback_query")
        if include_business_updates:
            allowed_updates.extend(TELEGRAM_BUSINESS_UPDATE_TYPES)
        payload: dict[str, Any] = {
            "timeout": timeout,
            "limit": 100,
            "allowed_updates": allowed_updates,
        }
        if offset is not None:
            payload["offset"] = offset
        result = await self.call("getUpdates", payload)
        if (
            not isinstance(result, list)
            or len(result) > 100
            or any(not isinstance(item, dict) for item in result)
        ):
            raise TelegramAPIError("Telegram returned an invalid update collection")
        return result


    async def answer_inline_query(
        self,
        inline_query_id: str,
        results: list[dict[str, Any]],
        *,
        cache_time: int = 0,
        is_personal: bool = True,
        next_offset: str | None = None,
    ) -> Any:
        """Return bounded text-article results for one Telegram inline query."""
        if (
            not isinstance(inline_query_id, str)
            or not 1 <= len(inline_query_id) <= 256
            or inline_query_id != inline_query_id.strip()
            or any(character.isspace() for character in inline_query_id)
        ):
            raise ValueError("Telegram inline query ID is invalid")
        if not isinstance(results, list) or len(results) > 50:
            raise ValueError("Telegram inline results must contain at most 50 entries")
        normalized: list[dict[str, Any]] = []
        for result in results:
            if (
                not isinstance(result, dict)
                or not {"type", "id", "title", "input_message_content"} <= set(result)
                or not set(result) <= {
                    "type", "id", "title", "description", "input_message_content"
                }
                or result.get("type") != "article"
            ):
                raise ValueError("Telegram inline article result is invalid")
            result_id = result.get("id")
            title = result.get("title")
            content = result.get("input_message_content")
            description = result.get("description")
            if (
                not isinstance(result_id, str)
                or not 1 <= len(result_id.encode("utf-8")) <= 64
                or not isinstance(title, str)
                or not title.strip()
                or _utf16_length(title) > 128
                or not isinstance(content, dict)
                or set(content) != {"message_text"}
                or not isinstance(content.get("message_text"), str)
                or not content["message_text"]
                or _utf16_length(content["message_text"]) > 4096
                or (
                    description is not None
                    and (
                        not isinstance(description, str)
                        or _utf16_length(description) > 256
                    )
                )
            ):
                raise ValueError("Telegram inline article fields are invalid")
            item: dict[str, Any] = {
                "type": "article",
                "id": result_id,
                "title": title.strip(),
                "input_message_content": {"message_text": content["message_text"]},
            }
            if description is not None:
                item["description"] = description
            normalized.append(item)
        if isinstance(cache_time, bool) or not isinstance(cache_time, int) or not 0 <= cache_time <= 3600:
            raise ValueError("Telegram inline cache time is invalid")
        if type(is_personal) is not bool:
            raise ValueError("Telegram inline personal-cache flag must be boolean")
        payload: dict[str, Any] = {
            "inline_query_id": inline_query_id,
            "results": normalized,
            "cache_time": cache_time,
            "is_personal": is_personal,
        }
        if next_offset is not None:
            if not isinstance(next_offset, str) or len(next_offset.encode("utf-8")) > 64:
                raise ValueError("Telegram inline next offset is invalid")
            payload["next_offset"] = next_offset
        return await self.call("answerInlineQuery", payload)

    async def answer_callback_query(
        self,
        callback_query_id: str,
        *,
        text: str | None = None,
        show_alert: bool = False,
        cache_time: int = 0,
    ) -> Any:
        """Acknowledge one bounded callback without interpreting its data as a command."""
        if (
            not isinstance(callback_query_id, str)
            or not 1 <= len(callback_query_id) <= 256
            or callback_query_id != callback_query_id.strip()
            or any(character.isspace() for character in callback_query_id)
        ):
            raise ValueError("Telegram callback query ID is invalid")
        if text is not None:
            if not isinstance(text, str) or _utf16_length(text) > 200:
                raise ValueError("Telegram callback answer text is invalid")
        if not isinstance(show_alert, bool):
            raise ValueError("Telegram callback alert flag must be a boolean")
        if isinstance(cache_time, bool) or not isinstance(cache_time, int) or not 0 <= cache_time <= 60:
            raise ValueError("Telegram callback cache time is invalid")
        payload: dict[str, Any] = {
            "callback_query_id": callback_query_id,
            "show_alert": show_alert,
            "cache_time": cache_time,
        }
        if text is not None:
            payload["text"] = text
        return await self.call("answerCallbackQuery", payload)

    async def set_my_commands(
        self,
        commands: list[dict[str, str]],
        *,
        scope: dict[str, Any] | None = None,
    ) -> Any:
        """Set a bounded command menu for a public or explicitly scoped chat."""
        if not isinstance(commands, list) or len(commands) > 100:
            raise ValueError("Telegram command list must contain at most 100 entries")
        normalized: list[dict[str, str]] = []
        seen: set[str] = set()
        for item in commands:
            if not isinstance(item, dict) or set(item) != {"command", "description"}:
                raise ValueError("Telegram command entry is invalid")
            command = item["command"]
            description = item["description"]
            if (
                not isinstance(command, str)
                or not re.fullmatch(r"[a-z0-9_]{1,32}", command)
                or command in seen
                or not isinstance(description, str)
                or not description.strip()
                or len(description) > 256
            ):
                raise ValueError("Telegram command entry is invalid")
            seen.add(command)
            normalized.append({"command": command, "description": description})

        payload: dict[str, Any] = {"commands": normalized}
        if scope is not None:
            if not isinstance(scope, dict):
                raise ValueError("Telegram command scope is invalid")
            scope_type = scope.get("type")
            if isinstance(scope_type, str) and scope_type in {"default", "all_private_chats"} and set(scope) == {"type"}:
                payload["scope"] = {"type": scope_type}
            elif (
                scope_type == "chat"
                and set(scope) == {"type", "chat_id"}
                and isinstance(scope.get("chat_id"), int)
                and not isinstance(scope.get("chat_id"), bool)
                and scope["chat_id"] > 0
            ):
                payload["scope"] = {"type": "chat", "chat_id": scope["chat_id"]}
            else:
                raise ValueError("Telegram command scope is invalid")
        return await self.call("setMyCommands", payload)

    async def send_message(self, chat_id: int, text: str) -> Any:
        if isinstance(chat_id, bool) or not isinstance(chat_id, int) or chat_id <= 0:
            raise ValueError("Telegram chat ID must be a positive integer")
        if not isinstance(text, str) or not text or _utf16_length(text) > 4096:
            raise ValueError("Telegram message must contain 1 to 4096 UTF-16 code units")
        return await self.call("sendMessage", {"chat_id": chat_id, "text": text})

    async def send_business_message(
        self,
        business_connection_id: str,
        chat_id: int,
        text: str,
    ) -> Any:
        """Send a message through one explicitly identified Telegram Business connection."""
        if (
            not isinstance(business_connection_id, str)
            or not business_connection_id
            or len(business_connection_id) > 256
            or business_connection_id != business_connection_id.strip()
            or any(character.isspace() for character in business_connection_id)
        ):
            raise ValueError("Telegram Business connection ID is invalid")
        if (
            isinstance(chat_id, bool)
            or not isinstance(chat_id, int)
            or not 0 < chat_id <= (1 << 53) - 1
        ):
            raise ValueError("Telegram Business chat ID is invalid")
        if (
            not isinstance(text, str)
            or not text
            or _utf16_length(text) > 4096
        ):
            raise ValueError(
                "Telegram Business message must contain 1 to 4096 UTF-16 code units"
            )
        return await self.call(
            "sendMessage",
            {
                "business_connection_id": business_connection_id,
                "chat_id": chat_id,
                "text": text,
            },
        )


    async def send_poll(
        self,
        chat_id: int,
        question: str,
        options: list[str] | tuple[str, ...],
        *,
        poll_type: str = "regular",
        is_anonymous: bool = True,
        allows_multiple_answers: bool = False,
        correct_option_id: int | None = None,
    ) -> Any:
        """Create a validated native Telegram poll or quiz."""
        if isinstance(chat_id, bool) or not isinstance(chat_id, int) or chat_id <= 0:
            raise ValueError("Telegram chat ID must be a positive integer")
        if not isinstance(question, str) or not question.strip() or _utf16_length(question) > 300:
            raise ValueError("Telegram poll question must contain 1 to 300 UTF-16 code units")
        if not isinstance(options, (list, tuple)) or not 2 <= len(options) <= 12:
            raise ValueError("Telegram poll must contain between 2 and 12 options")
        for option in options:
            if (
                not isinstance(option, str)
                or not option.strip()
                or _utf16_length(option) > 100
            ):
                raise ValueError("Each Telegram poll option must contain 1 to 100 UTF-16 code units")
        if poll_type not in {"regular", "quiz"}:
            raise ValueError("Telegram poll type must be regular or quiz")
        if type(is_anonymous) is not bool or type(allows_multiple_answers) is not bool:
            raise ValueError("Telegram poll flags must be boolean values")
        if poll_type == "quiz":
            if (
                isinstance(correct_option_id, bool)
                or not isinstance(correct_option_id, int)
                or not 0 <= correct_option_id < len(options)
            ):
                raise ValueError("Telegram quiz must identify one valid correct option")
            if allows_multiple_answers:
                raise ValueError("Telegram quiz cannot allow multiple answers")
        elif correct_option_id is not None:
            raise ValueError("A regular poll cannot define a correct option")

        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "question": question.strip(),
            "options": list(options),
            "type": poll_type,
            "is_anonymous": is_anonymous,
            "allows_multiple_answers": allows_multiple_answers,
        }
        if correct_option_id is not None:
            payload["correct_option_id"] = correct_option_id
        return await self.call("sendPoll", payload)


    async def send_photo(
        self,
        chat_id: int,
        photo: bytes,
        *,
        filename: str,
        caption: str | None = None,
    ) -> Any:
        """Upload a bounded JPEG or PNG photo to Telegram."""
        if isinstance(chat_id, bool) or not isinstance(chat_id, int) or chat_id <= 0:
            raise ValueError("Telegram chat ID must be a positive integer")
        if not isinstance(photo, bytes) or not 1 <= len(photo) <= MAX_TELEGRAM_PHOTO_BYTES:
            raise ValueError("Telegram photo must be non-empty and within the upload limit")
        if not isinstance(filename, str) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.(?:png|jpg|jpeg)", filename
        ):
            raise ValueError("Telegram photo filename is invalid")
        if photo.startswith(b"\x89PNG\r\n\x1a\n"):
            content_type = "image/png"
        elif photo.startswith(b"\xff\xd8\xff"):
            content_type = "image/jpeg"
        else:
            raise ValueError("Telegram photo must contain a valid PNG or JPEG signature")
        if caption is not None and (
            not isinstance(caption, str) or _utf16_length(caption) > 1024
        ):
            raise ValueError("Telegram photo caption exceeds the UTF-16 limit")

        data = {"chat_id": str(chat_id)}
        if caption:
            data["caption"] = caption
        try:
            response = await self._client.post(
                "sendPhoto",
                data=data,
                files={"photo": (filename, photo, content_type)},
                timeout=httpx.Timeout(120),
            )
        except httpx.HTTPError:
            raise TelegramAPIError("Telegram photo upload failed") from None
        return _decode_telegram_response(
            response,
            operation_error="Telegram photo upload failed",
        )


    async def send_video(
        self,
        chat_id: int,
        video: bytes,
        *,
        filename: str,
        caption: str | None = None,
    ) -> Any:
        """Upload a bounded MP4 using Telegram's multipart sendVideo method."""
        if isinstance(chat_id, bool) or not isinstance(chat_id, int) or chat_id <= 0:
            raise ValueError("Telegram chat ID must be a positive integer")
        if not isinstance(video, bytes) or not 12 <= len(video) <= MAX_TELEGRAM_VIDEO_BYTES:
            raise ValueError("Telegram video must be a non-empty MP4 within the upload limit")
        if not isinstance(filename, str) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.mp4", filename
        ):
            raise ValueError("Telegram video filename is invalid")
        if caption is not None and (
            not isinstance(caption, str) or _utf16_length(caption) > 1024
        ):
            raise ValueError("Telegram video caption exceeds the UTF-16 limit")
        if video[4:8] != b"ftyp":
            raise ValueError("Telegram video payload is not a valid MP4 container")

        data = {"chat_id": str(chat_id), "supports_streaming": "true"}
        if caption:
            data["caption"] = caption
        try:
            response = await self._client.post(
                "sendVideo",
                data=data,
                files={"video": (filename, video, "video/mp4")},
                timeout=httpx.Timeout(120),
            )
        except httpx.HTTPError:
            # HTTPX exceptions retain a request URL containing the bot token.
            raise TelegramAPIError("Telegram video upload failed") from None
        return _decode_telegram_response(
            response,
            operation_error="Telegram video upload failed",
        )

    async def download_file(
        self,
        file_id: str,
        *,
        max_bytes: int = MAX_TELEGRAM_DOWNLOAD_BYTES,
    ) -> bytes:
        """Download one Telegram file with strict path, redirect and byte limits."""
        if (
            not isinstance(file_id, str)
            or not 1 <= len(file_id) <= 1024
            or file_id != file_id.strip()
            or any(character.isspace() for character in file_id)
        ):
            raise ValueError("Telegram file ID is invalid")
        if (
            isinstance(max_bytes, bool)
            or not isinstance(max_bytes, int)
            or not 1 <= max_bytes <= MAX_TELEGRAM_DOWNLOAD_BYTES
        ):
            raise ValueError("Telegram download limit is invalid")

        metadata = await self.call("getFile", {"file_id": file_id})
        if not isinstance(metadata, dict):
            raise TelegramAPIError("Telegram returned invalid file metadata")
        declared_size = metadata.get("file_size")
        if declared_size is not None:
            if (
                isinstance(declared_size, bool)
                or not isinstance(declared_size, int)
                or declared_size < 0
            ):
                raise TelegramAPIError("Telegram returned invalid file size metadata")
            if declared_size > max_bytes:
                raise ValueError("Telegram file exceeds the configured download limit")

        file_path = metadata.get("file_path")
        if (
            not isinstance(file_path, str)
            or not 1 <= len(file_path) <= 1024
            or not re.fullmatch(r"[A-Za-z0-9._/-]+", file_path)
            or file_path.startswith("/")
            or file_path.endswith("/")
            or any(part in {"", ".", ".."} for part in file_path.split("/"))
        ):
            raise TelegramAPIError("Telegram returned an unsafe file path")

        chunks: list[bytes] = []
        total_bytes = 0
        try:
            async with self._file_client.stream(
                "GET",
                file_path,
                follow_redirects=False,
            ) as response:
                if 300 <= response.status_code < 400:
                    raise TelegramAPIError("Telegram file download redirect was rejected")
                if response.status_code != 200:
                    raise TelegramAPIError("Telegram file download failed")
                content_length = response.headers.get("content-length")
                if content_length is not None:
                    if not content_length.isdecimal() or int(content_length) > max_bytes:
                        raise ValueError("Telegram file exceeds the configured download limit")
                async for chunk in response.aiter_bytes(64 * 1024):
                    total_bytes += len(chunk)
                    if total_bytes > max_bytes:
                        raise ValueError("Telegram file exceeds the configured download limit")
                    chunks.append(chunk)
        except (ValueError, TelegramAPIError):
            raise
        except httpx.HTTPError:
            # HTTPX exceptions retain a request URL containing the bot token.
            raise TelegramAPIError("Telegram file download failed") from None

        if not chunks or total_bytes == 0:
            raise TelegramAPIError("Telegram returned an empty file")
        if declared_size is not None and total_bytes != declared_size:
            raise TelegramAPIError("Telegram file size did not match its metadata")
        return b"".join(chunks)

    async def send_document(
        self,
        chat_id: int,
        document: bytes,
        *,
        filename: str,
        caption: str | None = None,
    ) -> Any:
        """Upload a bounded allow-listed document using Telegram's multipart API."""
        if isinstance(chat_id, bool) or not isinstance(chat_id, int) or chat_id <= 0:
            raise ValueError("Telegram chat ID must be a positive integer")
        if (
            not isinstance(document, bytes)
            or not 1 <= len(document) <= MAX_TELEGRAM_DOCUMENT_BYTES
        ):
            raise ValueError("Telegram document must be non-empty and within the upload limit")
        if not isinstance(filename, str) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.(?:csv|txt|zip|pdf|png|jpe?g|webp|wav|json)",
            filename,
            re.IGNORECASE,
        ):
            raise ValueError("Telegram document filename is invalid")
        suffix = filename.rsplit(".", 1)[-1].lower()
        content_types = {
            "csv": "text/csv; charset=utf-8",
            "txt": "text/plain; charset=utf-8",
            "zip": "application/zip",
            "pdf": "application/pdf",
            "png": "image/png",
            "jpg": "image/jpeg",
            "jpeg": "image/jpeg",
            "webp": "image/webp",
            "wav": "audio/wav",
            "json": "application/json; charset=utf-8",
        }
        signatures = {
            "zip": document.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")),
            "pdf": document.startswith(b"%PDF-"),
            "png": document.startswith(b"\x89PNG\r\n\x1a\n"),
            "jpg": document.startswith(b"\xff\xd8\xff"),
            "jpeg": document.startswith(b"\xff\xd8\xff"),
            "webp": len(document) >= 12 and document[:4] == b"RIFF" and document[8:12] == b"WEBP",
            "wav": len(document) >= 12 and document[:4] == b"RIFF" and document[8:12] == b"WAVE",
        }
        if suffix in signatures and not signatures[suffix]:
            raise ValueError("Telegram document signature does not match its filename")
        if caption is not None and (
            not isinstance(caption, str) or _utf16_length(caption) > 1024
        ):
            raise ValueError("Telegram document caption exceeds the UTF-16 limit")

        data = {"chat_id": str(chat_id)}
        if caption:
            data["caption"] = caption
        try:
            response = await self._client.post(
                "sendDocument",
                data=data,
                files={"document": (filename, document, content_types[suffix])},
                timeout=httpx.Timeout(120),
            )
        except httpx.HTTPError:
            # HTTPX exceptions retain a request URL containing the bot token.
            raise TelegramAPIError("Telegram document upload failed") from None
        return _decode_telegram_response(
            response,
            operation_error="Telegram document upload failed",
        )

    async def close(self) -> None:
        await self._client.aclose()
        await self._file_client.aclose()
