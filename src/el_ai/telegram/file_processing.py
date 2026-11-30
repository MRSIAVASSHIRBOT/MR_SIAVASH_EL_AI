"""Bounded inbound Telegram attachment processing for the local polling runtime.

No uploaded content is executed. Files stay in memory, are classified by their
actual signatures, and are passed only to allow-listed ZIP/PDF/image processors.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from el_ai.telegram.api import TelegramAPIError
from el_ai.telegram.archive_tools import ArchiveToolError, inspect_zip
from el_ai.telegram.delivery import DeliveryStore, DeliveryStoreError, send_update_response
from el_ai.telegram.image_tools import (
    ImageToolError,
    OcrNotConfigured,
    apply_image_filter,
    decode_barcodes,
    extract_text_ocr,
    gif_to_animated_webp,
    rotate_image,
)
from el_ai.telegram.pdf_tools import PdfToolError, compress_pdf

MAX_TELEGRAM_DOWNLOAD_BYTES = 20_000_000
MAX_ZIP_ENTRIES_SHOWN = 18
MAX_BARCODE_TEXT_CHARS = 1000
_SUPPORTED_COMMANDS = frozenset({
    "/zipinfo", "/pdfcompress", "/ocr", "/qr", "/gray", "/blur",
    "/sharpen", "/rotate", "/webp",
})


def identify_attachment(payload: bytes) -> str | None:
    """Identify a supported file by content signature, never by its filename."""
    if not isinstance(payload, bytes) or not payload:
        return None
    if payload.startswith((b"PK\\x03\\x04", b"PK\\x05\\x06", b"PK\\x07\\x08")):
        return "zip"
    if payload.startswith(b"%PDF-"):
        return "pdf"
    if payload.startswith(b"\\x89PNG\\r\\n\\x1a\\n"):
        return "png"
    if payload.startswith(b"\\xff\\xd8\\xff"):
        return "jpeg"
    if payload.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if len(payload) >= 12 and payload[:4] == b"RIFF" and payload[8:12] == b"WEBP":
        return "webp"
    return None


def _caption_command(caption: object) -> tuple[str | None, list[str]]:
    if not isinstance(caption, str):
        return None, []
    value = caption.strip()
    if not value:
        return None, []
    parts = value.split()
    command = parts[0].split("@", 1)[0].lower()
    if not command.startswith("/"):
        return None, []
    return command, parts[1:]


def _clean_decoded_text(value: str) -> str:
    cleaned = "".join(
        character for character in value
        if character in "\\n\\t" or ord(character) >= 32 and ord(character) != 127
    )
    return cleaned[:MAX_BARCODE_TEXT_CHARS]


def _zip_summary(payload: bytes) -> str:
    entries = inspect_zip(payload)
    files = [entry for entry in entries if not entry.is_directory]
    total_bytes = sum(entry.uncompressed_bytes for entry in files)
    lines = [
        "گزارش امن فایل ZIP",
        f"تعداد موارد: {len(entries)}",
        f"فایل‌ها: {len(files)}",
        f"حجم بازشدهٔ اعلام‌شده: {total_bytes:,} بایت",
        "هیچ فایلی اجرا یا روی سیستم استخراج نشد.",
    ]
    for entry in entries[:MAX_ZIP_ENTRIES_SHOWN]:
        suffix = "/" if entry.is_directory else ""
        size = f" · {entry.uncompressed_bytes:,} بایت" if not entry.is_directory else ""
        lines.append(f"• {entry.path}{suffix}{size}")
    if len(entries) > MAX_ZIP_ENTRIES_SHOWN:
        lines.append(f"… و {len(entries) - MAX_ZIP_ENTRIES_SHOWN} مورد دیگر")
    return "\\n".join(lines)


async def send_update_document(
    api: Any,
    store: DeliveryStore,
    *,
    update_id: int,
    chat_id: int,
    document: bytes,
    filename: str,
    caption: str,
) -> str:
    """Send one output file with the same conservative delivery checkpoint rules as text."""
    if not isinstance(document, bytes) or not document:
        raise ValueError("Output document is empty")
    marker = json.dumps(
        {
            "action": "telegram-file-output-v1",
            "filename": filename,
            "sha256": hashlib.sha256(document).hexdigest(),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    state = store.prepare_update(update_id, chat_id, [marker])
    if state == "sent":
        return "already_delivered"
    if state == "quarantined":
        return "quarantined"
    if not store.begin_chunk(update_id, 0):
        return "quarantined"

    try:
        result = await api.send_document(
            chat_id,
            document,
            filename=filename,
            caption=caption,
        )
    except TelegramAPIError as exc:
        if exc.definitely_not_sent:
            store.mark_pending_after_rejection(update_id, 0)
            raise
        store.mark_unknown(update_id, 0)
        return "quarantined"
    except Exception:
        store.mark_unknown(update_id, 0)
        return "quarantined"

    message_id = result.get("message_id") if isinstance(result, dict) else None
    if isinstance(message_id, bool) or not isinstance(message_id, int) or message_id < 1:
        store.mark_unknown(update_id, 0)
        return "quarantined"
    store.mark_sent(update_id, 0, message_id)
    return "delivered"


async def process_telegram_attachment(
    api: Any,
    store: DeliveryStore,
    *,
    update_id: int,
    chat_id: int,
    message: dict[str, Any],
) -> str:
    """Download, classify and process one bounded Telegram document or photo."""
    document_meta = message.get("document")
    photo_meta = message.get("photo")
    if (document_meta is None) == (photo_meta is None):
        return await send_update_response(
            api, store, update_id=update_id, chat_id=chat_id,
            response="فقط یک فایل یا تصویر را در هر پیام ارسال کن.",
        )

    media = document_meta if document_meta is not None else photo_meta
    if not isinstance(media, dict):
        return await send_update_response(
            api, store, update_id=update_id, chat_id=chat_id,
            response="ساختار فایل دریافتی معتبر نیست.",
        )
    file_id = media.get("file_id")
    file_size = media.get("file_size")
    if (
        not isinstance(file_id, str)
        or not 1 <= len(file_id) <= 1024
        or file_id != file_id.strip()
        or any(character.isspace() for character in file_id)
    ):
        return await send_update_response(
            api, store, update_id=update_id, chat_id=chat_id,
            response="شناسهٔ فایل معتبر نیست.",
        )
    if file_size is not None and (
        isinstance(file_size, bool)
        or not isinstance(file_size, int)
        or file_size < 0
    ):
        return await send_update_response(
            api, store, update_id=update_id, chat_id=chat_id,
            response="اندازهٔ اعلام‌شدهٔ فایل معتبر نیست.",
        )
    if file_size is not None and file_size > MAX_TELEGRAM_DOWNLOAD_BYTES:
        return await send_update_response(
            api, store, update_id=update_id, chat_id=chat_id,
            response="حجم فایل از سقف دانلود ربات تلگرام (۲۰ مگابایت) بیشتر است.",
        )

    payload = await api.download_file(
        file_id,
        max_bytes=MAX_TELEGRAM_DOWNLOAD_BYTES,
    )
    if not isinstance(payload, bytes) or not payload:
        raise TelegramAPIError("Telegram file download returned an empty payload")
    if len(payload) > MAX_TELEGRAM_DOWNLOAD_BYTES:
        raise TelegramAPIError("Telegram file download exceeded the configured limit")

    kind = identify_attachment(payload)
    if kind is None:
        return await send_update_response(
            api, store, update_id=update_id, chat_id=chat_id,
            response=(
                "این قالب پشتیبانی نمی‌شود. قالب‌های فعلی: ZIP، PDF، PNG، JPEG، GIF و WebP. "
                "فایل‌های اجرایی یا ناشناخته اجرا نمی‌شوند."
            ),
        )

    command, arguments = _caption_command(message.get("caption"))
    if command is not None and command not in _SUPPORTED_COMMANDS:
        return await send_update_response(
            api, store, update_id=update_id, chat_id=chat_id,
            response="دستور پیوست ناشناخته است. از /help برای دیدن فرمان‌های فایل استفاده کن.",
        )

    if command == "/zipinfo" or (command is None and kind == "zip"):
        try:
            response = _zip_summary(payload)
        except ArchiveToolError:
            response = "ساختار ZIP معتبر نیست یا از محدودیت‌های امنیتی پردازش خارج است."
        return await send_update_response(
            api, store, update_id=update_id, chat_id=chat_id, response=response,
        )

    if command == "/pdfcompress" or (command is None and kind == "pdf"):
        if kind != "pdf":
            response = "فرمان /pdfcompress فقط برای فایل PDF معتبر است."
            return await send_update_response(
                api, store, update_id=update_id, chat_id=chat_id, response=response,
            )
        try:
            output = compress_pdf(payload)
        except PdfToolError:
            return await send_update_response(
                api, store, update_id=update_id, chat_id=chat_id,
                response="ساختار PDF معتبر نیست یا از محدودیت‌های اندازه/تعداد صفحه خارج است.",
            )
        if len(output) >= len(payload):
            return await send_update_response(
                api, store, update_id=update_id, chat_id=chat_id,
                response="فشرده‌سازی انجام شد، اما حجم فایل کمتر نشد؛ نسخهٔ اصلی حفظ شد.",
            )
        return await send_update_document(
            api, store, update_id=update_id, chat_id=chat_id,
            document=output, filename=f"compressed-{update_id}.pdf",
            caption="نسخهٔ فشرده‌شدهٔ PDF",
        )

    if command in {"/ocr", "/qr", "/gray", "/blur", "/sharpen", "/rotate", "/webp"} or (
        command is None and kind in {"png", "jpeg", "gif", "webp"}
    ):
        if kind not in {"png", "jpeg", "gif", "webp"}:
            return await send_update_response(
                api, store, update_id=update_id, chat_id=chat_id,
                response="این فرمان فقط برای فایل تصویری پشتیبانی‌شده است.",
            )
        if command in {"/gray", "/blur", "/sharpen"}:
            filter_name = "grayscale" if command == "/gray" else command[1:]
            try:
                output = apply_image_filter(payload, filter_name)
            except ImageToolError:
                return await send_update_response(
                    api, store, update_id=update_id, chat_id=chat_id,
                    response="تصویر قابل پردازش نیست یا از محدودیت‌های ایمنی خارج است.",
                )
            return await send_update_document(
                api, store, update_id=update_id, chat_id=chat_id,
                document=output, filename=f"edited-{update_id}.png",
                caption="تصویر ویرایش‌شده",
            )
        if command == "/rotate":
            if len(arguments) != 1 or arguments[0] not in {"90", "180", "270"}:
                return await send_update_response(
                    api, store, update_id=update_id, chat_id=chat_id,
                    response="روش استفاده در کپشن فایل: /rotate 90 یا /rotate 180 یا /rotate 270",
                )
            try:
                output = rotate_image(payload, int(arguments[0]))
            except ImageToolError:
                return await send_update_response(
                    api, store, update_id=update_id, chat_id=chat_id,
                    response="تصویر قابل چرخش نیست یا از محدودیت‌های ایمنی خارج است.",
                )
            return await send_update_document(
                api, store, update_id=update_id, chat_id=chat_id,
                document=output, filename=f"rotated-{update_id}.png",
                caption="تصویر چرخانده‌شده",
            )
        if command == "/webp":
            if kind != "gif":
                return await send_update_response(
                    api, store, update_id=update_id, chat_id=chat_id,
                    response="فرمان /webp فقط برای GIF متحرک پشتیبانی می‌شود.",
                )
            try:
                output = gif_to_animated_webp(payload)
            except ImageToolError:
                return await send_update_response(
                    api, store, update_id=update_id, chat_id=chat_id,
                    response="GIF معتبر نیست یا از سقف فریم/مدت/پیکسل خارج است.",
                )
            return await send_update_document(
                api, store, update_id=update_id, chat_id=chat_id,
                document=output, filename=f"animation-{update_id}.webp",
                caption="نسخهٔ متحرک WebP",
            )
        if command == "/qr":
            try:
                results = decode_barcodes(payload)
            except ImageToolError:
                results = ()
            if not results:
                response = "هیچ QR یا بارکد قابل‌خواندنی پیدا نشد."
            else:
                lines = ["نتیجهٔ خواندن QR/بارکد (محتوا خودکار باز یا اجرا نمی‌شود):"]
                for item in results[:20]:
                    text = _clean_decoded_text(item.text)
                    lines.append(f"• {item.format}: {text or '[محتوای غیرقابل‌نمایش]'}")
                response = "\\n".join(lines)
            return await send_update_response(
                api, store, update_id=update_id, chat_id=chat_id, response=response,
            )
        try:
            extracted = extract_text_ocr(payload, languages="fas+eng")
        except OcrNotConfigured:
            response = "OCR در این اجرا آماده نیست؛ نصب Tesseract و دادهٔ زبان فارسی/انگلیسی لازم است."
        except ImageToolError:
            response = "تصویر قابل OCR نیست یا پردازش از سقف زمانی/اندازه عبور کرد."
        else:
            response = (
                f"متن استخراج‌شده از تصویر:\\n{extracted[:3500]}"
                if extracted
                else "متنی برای OCR پیدا نشد. برای خواندن QR یا بارکد، فایل را با کپشن /qr بفرست."
            )
        return await send_update_response(
            api, store, update_id=update_id, chat_id=chat_id, response=response,
        )

    return await send_update_response(
        api, store, update_id=update_id, chat_id=chat_id,
        response=(
            "فایل دریافت شد، اما نوع آن با فرمان انتخابی سازگار نیست. "
            "قابلیت‌ها: /zipinfo، /pdfcompress، /ocr، /qr، /gray، /blur، /sharpen، /rotate 90 و /webp."
        ),
    )
