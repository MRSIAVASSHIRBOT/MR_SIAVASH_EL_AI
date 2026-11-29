"""Explicit, private-chat Telegram media processing with bounded in-memory inputs."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from el_ai.telegram.api import MAX_TELEGRAM_DOWNLOAD_BYTES, TelegramAPIError
from el_ai.telegram.archive_tools import ArchiveToolError, inspect_zip, create_zip
from el_ai.telegram.image_tools import (
    ImageToolError,
    OcrNotConfigured,
    add_watermark,
    apply_image_filter,
    crop_image,
    decode_barcodes,
    extract_text_ocr,
    gif_to_animated_webp,
    rotate_image,
)
from el_ai.telegram.pdf_tools import PdfToolError, compress_pdf, inspect_pdf, split_pdf


@dataclass(frozen=True, slots=True)
class MediaProcessingResult:
    text: str | None = None
    document: bytes | None = None
    filename: str | None = None
    caption: str | None = None

    def __post_init__(self) -> None:
        if self.document is None:
            if self.filename is not None:
                raise ValueError("Filename cannot be set without an output document")
        elif (
            not isinstance(self.document, bytes)
            or not self.document
            or not isinstance(self.filename, str)
            or not self.filename
        ):
            raise ValueError("Media document output is invalid")
        if self.text is not None and not isinstance(self.text, str):
            raise ValueError("Media response text is invalid")


_USAGE = (
    "پردازش فایل در چت خصوصی:\n"
    "/ocr — استخراج متن فارسی/انگلیسی از عکس\n"
    "/qr — خواندن QR یا بارکد از عکس\n"
    "/pdf info — تعداد صفحه‌های PDF\n"
    "/pdf compress — فشرده‌سازی PDF\n"
    "/pdf split 1-3;4-6 — جداسازی بازه‌های صفحه و دریافت ZIP\n"
    "/zip inspect — نمایش فهرست امن فایل‌های ZIP\n"
    "/img rotate 90|180|270 — چرخاندن تصویر\n"
    "/img filter grayscale|blur|sharpen|autocontrast — فیلتر تصویر\n"
    "/img crop L,T,R,B — برش تصویر\n"
    "/img watermark TEXT — واترمارک ساده\n"
    "/gif webp — تبدیل GIF به WebP متحرک"
)


def _private_sender_and_chat(message: dict[str, Any]) -> int:
    if not isinstance(message, dict):
        raise ValueError("Telegram message is invalid")
    chat = message.get("chat")
    sender = message.get("from")
    if (
        not isinstance(chat, dict)
        or chat.get("type") != "private"
        or isinstance(chat.get("id"), bool)
        or not isinstance(chat.get("id"), int)
        or chat["id"] <= 0
        or not isinstance(sender, dict)
        or isinstance(sender.get("id"), bool)
        or not isinstance(sender.get("id"), int)
        or sender["id"] <= 0
    ):
        raise ValueError("Media processing is available only in an authorized private chat")
    return sender["id"]


def _caption_command(message: dict[str, Any]) -> tuple[str, str]:
    caption = message.get("caption")
    if not isinstance(caption, str) or not caption.strip():
        return "", ""
    if len(caption) > 1024 or any(ord(char) < 0x20 and char not in "\t\n" for char in caption):
        raise ValueError("Media caption is invalid")
    parts = caption.strip().split(maxsplit=2)
    command = parts[0].split("@", 1)[0].lower()
    argument = " ".join(parts[1:]).strip() if len(parts) > 1 else ""
    return command, argument


def _media_source(message: dict[str, Any]) -> tuple[str, str, int | None]:
    document = message.get("document")
    photo = message.get("photo")
    if (document is None) == (photo is None):
        raise ValueError("Exactly one supported Telegram media item is required")
    if isinstance(document, dict):
        file_id = document.get("file_id")
        declared_size = document.get("file_size")
        mime_type = document.get("mime_type", "")
        if mime_type and not isinstance(mime_type, str):
            raise ValueError("Telegram document MIME type is invalid")
        if not isinstance(file_id, str):
            raise ValueError("Telegram document metadata is invalid")
        return file_id, "document", declared_size
    if isinstance(photo, dict):
        file_id = photo.get("file_id")
        declared_size = photo.get("file_size")
        if not isinstance(file_id, str):
            raise ValueError("Telegram photo metadata is invalid")
        return file_id, "photo", declared_size
    raise ValueError("Telegram media metadata is invalid")


def _validate_declared_size(value: object) -> int | None:
    if value is None:
        return None
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not 1 <= value <= MAX_TELEGRAM_DOWNLOAD_BYTES
    ):
        raise ValueError("Telegram file size exceeds the supported limit")
    return value


def _format_barcodes(results: tuple[Any, ...]) -> str:
    if not results:
        return "هیچ QR یا بارکد قابل‌خواندنی در تصویر پیدا نشد."
    lines = ["نتیجهٔ خواندن بارکد:"]
    for index, item in enumerate(results[:10], start=1):
        clean = "".join(
            char for char in item.text
            if ord(char) >= 0x20 and ord(char) != 0x7F
        )[:240]
        if clean:
            lines.append(f"{index}. {item.format}: {clean}")
    return "\n".join(lines)[:3500]


def _parse_pdf_ranges(argument: str) -> tuple[tuple[int, int], ...]:
    if not argument or len(argument) > 200:
        raise ValueError("PDF page ranges are invalid")
    parts = argument.split(";")
    if not 1 <= len(parts) <= 20:
        raise ValueError("PDF split accepts up to 20 ranges")
    ranges: list[tuple[int, int]] = []
    for part in parts:
        match = re.fullmatch(r"\s*(\d{1,3})\s*-\s*(\d{1,3})\s*", part)
        if match is None:
            raise ValueError("Use PDF page ranges such as 1-3;4-6")
        first, last = int(match.group(1)), int(match.group(2))
        if not 1 <= first <= last <= 250:
            raise ValueError("PDF page ranges must be between 1 and 250")
        ranges.append((first - 1, last))
    return tuple(ranges)


async def process_private_media(
    api: Any,
    message: dict[str, Any],
) -> MediaProcessingResult:
    """Download, validate, process and return a result without persistent file storage."""
    _private_sender_and_chat(message)
    command, argument = _caption_command(message)
    if command not in {"/ocr", "/qr", "/pdf", "/zip", "/img", "/gif"}:
        return MediaProcessingResult(text=_USAGE)

    file_id, media_kind, declared_size_raw = _media_source(message)
    declared_size = _validate_declared_size(declared_size_raw)
    if command in {"/ocr", "/qr", "/img"} and media_kind != "photo":
        return MediaProcessingResult(text="این فرمان فقط برای عکس پشتیبانی می‌شود.")
    if command in {"/pdf", "/zip", "/gif"} and media_kind != "document":
        return MediaProcessingResult(text="این فرمان باید همراه فایل به‌صورت سند ارسال شود.")

    try:
        file_info = await api.get_file(file_id, max_bytes=MAX_TELEGRAM_DOWNLOAD_BYTES)
        if declared_size is not None and file_info.file_size is not None and declared_size != file_info.file_size:
            raise TelegramAPIError("Telegram file metadata size mismatch")
        expected_size = declared_size if declared_size is not None else file_info.file_size
        payload = await api.download_file(
            file_info.file_path,
            max_bytes=MAX_TELEGRAM_DOWNLOAD_BYTES,
            expected_size=expected_size,
        )
    except TelegramAPIError:
        return MediaProcessingResult(
            text="دریافت فایل از تلگرام موفق نشد یا فایل از سقف مجاز بزرگ‌تر است."
        )

    try:
        if command == "/ocr":
            if argument:
                return MediaProcessingResult(text="روش استفاده: کپشن عکس را فقط با /ocr ارسال کن.")
            try:
                text = extract_text_ocr(payload)
            except OcrNotConfigured:
                return MediaProcessingResult(
                    text="OCR هنوز روی میزبان پیکربندی نشده است؛ Tesseract و دادهٔ زبان فارسی fas لازم است."
                )
            if not text:
                return MediaProcessingResult(text="متنی در تصویر شناسایی نشد.")
            return MediaProcessingResult(text=f"متن شناسایی‌شده:\n{text[:3500]}")

        if command == "/qr":
            if argument:
                return MediaProcessingResult(text="روش استفاده: کپشن عکس را فقط با /qr ارسال کن.")
            return MediaProcessingResult(text=_format_barcodes(decode_barcodes(payload)))

        if command == "/pdf":
            if argument == "info":
                pages, size = inspect_pdf(payload)
                return MediaProcessingResult(text=f"PDF معتبر است.\nتعداد صفحه: {pages}\nحجم فایل: {size:,} بایت")
            if argument == "compress":
                result = compress_pdf(payload)
                return MediaProcessingResult(
                    document=result,
                    filename="compressed.pdf",
                    caption=f"PDF فشرده‌شده · {len(result):,} بایت",
                )
            if argument.startswith("split "):
                ranges = _parse_pdf_ranges(argument[6:].strip())
                parts = split_pdf(payload, ranges)
                files = {
                    f"part-{index:02d}.pdf": content
                    for index, content in enumerate(parts, start=1)
                }
                archive = create_zip(files)
                return MediaProcessingResult(
                    document=archive,
                    filename="pdf-pages.zip",
                    caption=f"{len(parts)} بخش PDF داخل ZIP",
                )
            return MediaProcessingResult(text="روش استفاده: /pdf info یا /pdf compress یا /pdf split 1-3;4-6")

        if command == "/zip":
            if argument != "inspect":
                return MediaProcessingResult(text="روش استفاده: /zip inspect")
            entries = inspect_zip(payload)
            visible = entries[:20]
            lines = [f"ZIP معتبر است · {len(entries)} ورودی"]
            for entry in visible:
                kind = "پوشه" if entry.is_directory else "فایل"
                lines.append(
                    f"• {kind}: {entry.path[:120]} · {entry.uncompressed_bytes:,} بایت"
                )
            if len(entries) > 20:
                lines.append(f"نمایش ۲۰ ورودی از {len(entries)}")
            return MediaProcessingResult(text="\n".join(lines))

        if command == "/gif":
            if argument != "webp":
                return MediaProcessingResult(text="روش استفاده: /gif webp")
            result = gif_to_animated_webp(payload)
            return MediaProcessingResult(
                document=result,
                filename="animated.webp",
                caption="GIF به WebP متحرک تبدیل شد.",
            )

        if command == "/img":
            parts = argument.split(maxsplit=1)
            if not parts:
                return MediaProcessingResult(text="روش استفاده: /img rotate 90 یا /img filter grayscale")
            operation = parts[0].lower()
            value = parts[1].strip() if len(parts) > 1 else ""
            if operation == "rotate":
                if value not in {"90", "180", "270"}:
                    return MediaProcessingResult(text="چرخش مجاز: 90، 180 یا 270 درجه.")
                result = rotate_image(payload, int(value))
            elif operation == "filter":
                if value not in {"grayscale", "blur", "sharpen", "autocontrast"}:
                    return MediaProcessingResult(text="فیلتر مجاز: grayscale، blur، sharpen، autocontrast.")
                result = apply_image_filter(payload, value)
            elif operation == "watermark":
                if not value:
                    return MediaProcessingResult(text="روش استفاده: /img watermark متن")
                result = add_watermark(payload, value)
            elif operation == "crop":
                match = re.fullmatch(r"\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*", value)
                if match is None:
                    return MediaProcessingResult(text="روش استفاده: /img crop LEFT,TOP,RIGHT,BOTTOM")
                result = crop_image(payload, tuple(int(x) for x in match.groups()))
            else:
                return MediaProcessingResult(text="عملیات تصویر پشتیبانی نمی‌شود؛ /help را ببین.")
            return MediaProcessingResult(
                document=result,
                filename="edited-image.png",
                caption="تصویر ویرایش‌شده",
            )

    except (ImageToolError, PdfToolError, ArchiveToolError, ValueError):
        return MediaProcessingResult(
            text="فایل یا فرمان معتبر نیست، یا محدودیت‌های امنیتی پردازش رعایت نشده است."
        )
    return MediaProcessingResult(text=_USAGE)
