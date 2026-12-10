"""Owner-only, size-bounded OpenMontage MP4 import from Telegram documents."""

from __future__ import annotations

import re
from uuid import UUID

MAX_OPENMONTAGE_IMPORT_BYTES = 20_000_000
_IMPORT_CAPTION = re.compile(
    r"/openmontageimport(?:@[A-Za-z0-9_]{1,32})?\\s+([0-9a-fA-F-]{36})",
    re.ASCII,
)


class OpenMontageImportError(ValueError):
    """Raised when an OpenMontage import document or caption is invalid."""


def has_openmontage_import_command(caption: object) -> bool:
    if not isinstance(caption, str):
        return False
    command = caption.strip().split(maxsplit=1)[0].split("@", 1)[0].lower() if caption.strip() else ""
    return command == "/openmontageimport"


def parse_openmontage_import_caption(caption: object) -> str:
    if not isinstance(caption, str):
        raise OpenMontageImportError("An OpenMontage import caption is required")
    match = _IMPORT_CAPTION.fullmatch(caption.strip())
    if match is None:
        raise OpenMontageImportError("Use /openmontageimport followed by a valid draft UUID")
    try:
        return str(UUID(match.group(1)))
    except ValueError as exc:
        raise OpenMontageImportError("The content draft UUID is invalid") from exc


async def import_openmontage_bytes(
    hub,
    *,
    telegram_user_id: int,
    draft_id: str,
    update_id: int,
    content: object,
) -> dict[str, object]:
    """Validate already-downloaded MP4 bytes and attach them using HUB idempotency."""
    if not isinstance(telegram_user_id, int) or isinstance(telegram_user_id, bool) or telegram_user_id <= 0:
        raise OpenMontageImportError("The Telegram owner identity is invalid")
    if isinstance(update_id, bool) or not isinstance(update_id, int) or update_id < 0:
        raise OpenMontageImportError("The Telegram update identity is invalid")
    try:
        canonical_draft_id = str(UUID(draft_id))
    except (TypeError, ValueError) as exc:
        raise OpenMontageImportError("The content draft UUID is invalid") from exc
    if (
        not isinstance(content, bytes)
        or not 12 <= len(content) <= MAX_OPENMONTAGE_IMPORT_BYTES
        or content[4:8] != b"ftyp"
    ):
        raise OpenMontageImportError("The received file is not a valid MP4 container under 20 MB")

    return await hub.upload_openmontage_media(
        telegram_user_id,
        canonical_draft_id,
        content,
        idempotency_key=f"el-ai:{telegram_user_id}:{update_id}:openmontage-import",
    )


async def import_openmontage_document(
    api,
    hub,
    *,
    telegram_user_id: int,
    draft_id: str,
    update_id: int,
    document: object,
) -> dict[str, object]:
    """Download a Telegram Document then reuse the bridge-safe byte validator."""
    if not isinstance(telegram_user_id, int) or isinstance(telegram_user_id, bool) or telegram_user_id <= 0:
        raise OpenMontageImportError("The Telegram owner identity is invalid")
    if isinstance(update_id, bool) or not isinstance(update_id, int) or update_id < 0:
        raise OpenMontageImportError("The Telegram update identity is invalid")
    try:
        canonical_draft_id = str(UUID(draft_id))
    except (TypeError, ValueError) as exc:
        raise OpenMontageImportError("The content draft UUID is invalid") from exc
    if not isinstance(document, dict):
        raise OpenMontageImportError("Send the MP4 as a Telegram Document")
    file_id = document.get("file_id")
    if not isinstance(file_id, str) or not file_id:
        raise OpenMontageImportError("Telegram did not provide a valid file identifier")
    file_size = document.get("file_size")
    if file_size is not None:
        if isinstance(file_size, bool) or not isinstance(file_size, int) or file_size < 1:
            raise OpenMontageImportError("Telegram file size metadata is invalid")
        if file_size > MAX_OPENMONTAGE_IMPORT_BYTES:
            raise OpenMontageImportError("The Telegram MP4 import limit is 20 MB")

    try:
        content = await api.download_file(
            file_id,
            max_bytes=MAX_OPENMONTAGE_IMPORT_BYTES,
        )
    except ValueError as exc:
        raise OpenMontageImportError("The Telegram file is invalid or exceeds 20 MB") from exc
    return await import_openmontage_bytes(
        hub,
        telegram_user_id=telegram_user_id,
        draft_id=canonical_draft_id,
        update_id=update_id,
        content=content,
    )


def format_openmontage_import_response(result: object) -> str:
    """Describe a completed import without overstating replay or approval state."""
    if not isinstance(result, dict):
        raise OpenMontageImportError("The HUB import response is invalid")
    if result.get("idempotent_replay") is True:
        return (
            "این Update قبلاً پردازش شده است؛ فایل دوباره ذخیره نشد.\\n"
            "برای مشاهدهٔ وضعیت فعلی، Draft را در HUB بررسی کن."
        )
    version = result.get("draft_version")
    version_label = (
        str(version)
        if isinstance(version, int) and not isinstance(version, bool)
        else "به‌روزرسانی‌شده"
    )
    return (
        "فایل MP4 در Media Library ذخیره و به Draft متصل شد.\\n"
        f"نسخهٔ جدید Draft: {version_label}\\n"
        "تأیید قبلی پاک شد؛ هیچ رندر، تأیید یا انتشاری آغاز نشد."
    )
