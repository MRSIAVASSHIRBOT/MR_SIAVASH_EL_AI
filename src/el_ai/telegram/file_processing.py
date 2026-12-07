"""Bounded inbound Telegram attachment processing for the local polling runtime.

No uploaded content is executed. Files stay in memory, are classified by their
actual signatures, and are passed only to allow-listed ZIP/PDF/image processors.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from el_ai.telegram.api import TelegramAPIError
from el_ai.telegram.archive_tools import ArchiveToolError, inspect_zip
from el_ai.telegram.delivery import DeliveryStore, send_update_response
from el_ai.telegram.image_tools import (
    ImageToolError,
    OcrNotConfigured,
    apply_image_filter,
    decode_barcodes,
    extract_text_ocr,
    gif_to_animated_webp,
    rotate_image,
)
from el_ai.telegram.pdf_tools import PdfToolError, compress_pdf, extract_pdf_text
from el_ai.media.spatial_audio import (
    HRTFConfig,
    SpatialAudioConfig,
    SpatialAudioError,
    process_hrtf_audio_bytes,
    process_spatial_audio_bytes,
)

MAX_TELEGRAM_DOWNLOAD_BYTES = 20_000_000
MAX_ZIP_ENTRIES_SHOWN = 18
MAX_BARCODE_TEXT_CHARS = 1000
MAX_ANALYSIS_TEXT_CHARS = 3_500
MAX_TEXT_ATTACHMENT_BYTES = 1_000_000
_SPATIAL_AUDIO_PRESETS = {
    "3d": (12.0, 0.08, "سه‌بعدی"),
    "8d": (6.0, 0.22, "هشت‌بعدی"),
}
_SUPPORTED_COMMANDS = frozenset({
    "/zipinfo", "/pdfcompress", "/ocr", "/qr", "/gray", "/blur",
    "/sharpen", "/rotate", "/webp", "/spatial", "/analyze",
})


def identify_attachment(payload: bytes) -> str | None:
    """Identify a supported file by content signature, never by its filename."""
    if not isinstance(payload, bytes) or not payload:
        return None
    if payload.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")):
        return "zip"
    if payload.startswith(b"%PDF-"):
        return "pdf"
    if len(payload) <= MAX_TEXT_ATTACHMENT_BYTES:
        try:
            decoded = payload.decode("utf-8-sig")
        except UnicodeDecodeError:
            decoded = ""
        if (
            decoded.strip()
            and "\\x00" not in decoded
            and all(
                character in "\\n\\r\\t" or ord(character) >= 32 and ord(character) != 127
                for character in decoded
            )
        ):
            return "text"
    if len(payload) >= 12 and payload[:4] == b"RIFF" and payload[8:12] == b"WAVE":
        return "wav"
    if payload.startswith(b"fLaC"):
        return "flac"
    if payload.startswith(b"OggS"):
        return "ogg"
    if payload.startswith(b"ID3") or (len(payload) >= 2 and payload[0] == 0xFF and (payload[1] & 0xE0) == 0xE0):
        return "mp3"
    if (
        len(payload) >= 12
        and payload[4:8] == b"ftyp"
        and payload[8:12] in {b"M4A ", b"M4B ", b"M4P ", b"F4A ", b"F4B "}
    ):
        return "m4a"
    if payload.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if payload.startswith(b"\xff\xd8\xff"):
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
        if character in "\n\t" or ord(character) >= 32 and ord(character) != 127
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
    return "\n".join(lines)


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


@dataclass(frozen=True, slots=True)
class AttachmentProcessingResult:
    """Pure bounded result; transport adapters decide how to deliver it."""

    message: str | None = None
    document: bytes | None = None
    filename: str | None = None
    caption: str | None = None


def _document_result(
    document: bytes,
    *,
    filename: str,
    caption: str,
) -> AttachmentProcessingResult:
    if not isinstance(document, bytes) or not document:
        return AttachmentProcessingResult(
            message="پردازش فایل خروجی معتبری تولید نکرد."
        )
    if len(document) > MAX_TELEGRAM_DOWNLOAD_BYTES:
        return AttachmentProcessingResult(
            message="حجم خروجی از سقف امن ۲۰ مگابایت بیشتر شد؛ فایل ارسال نشد."
        )
    return AttachmentProcessingResult(
        document=document,
        filename=filename,
        caption=caption,
    )


def process_attachment_bytes(
    payload: bytes,
    *,
    update_id: int,
    caption: object = None,
    hrtf_sofa_path: str | Path | None = None,
    is_owner: bool = False,
    effect_profile: str | None = None,
) -> AttachmentProcessingResult:
    """Process one bounded attachment using only allow-listed transforms and configured local assets."""
    if not isinstance(payload, bytes) or not payload:
        return AttachmentProcessingResult(message="فایل خالی یا نامعتبر است.")
    if len(payload) > MAX_TELEGRAM_DOWNLOAD_BYTES:
        return AttachmentProcessingResult(
            message="حجم فایل از سقف دانلود امن (۲۰ مگابایت) بیشتر است."
        )
    if isinstance(update_id, bool) or not isinstance(update_id, int) or update_id < 0:
        return AttachmentProcessingResult(message="شناسهٔ درخواست معتبر نیست.")
    if effect_profile is not None and (
        not isinstance(effect_profile, str) or effect_profile not in _SPATIAL_AUDIO_PRESETS
    ):
        return AttachmentProcessingResult(message="انتخاب افکت صوتی معتبر نیست؛ فقط 3D یا 8D پذیرفته می‌شود.")

    command, arguments = _caption_command(caption)
    if command is not None and command not in _SUPPORTED_COMMANDS:
        return AttachmentProcessingResult(
            message="دستور پیوست ناشناخته است. از /help برای دیدن فرمان‌های فایل استفاده کن."
        )

    kind = identify_attachment(payload)
    if kind is None:
        return AttachmentProcessingResult(
            message=(
                "این قالب پشتیبانی نمی‌شود. قالب‌های فعلی: ZIP، PDF، PNG، JPEG، GIF، WebP، WAV، FLAC، OGG، MP3 و M4A. "
                "فایل‌های اجرایی یا ناشناخته اجرا نمی‌شوند."
            )
        )

    if command == "/spatial":
        if kind not in {"wav", "flac", "ogg", "mp3", "m4a"}:
            return AttachmentProcessingResult(
                message="فرمان /spatial فقط برای فایل صوتی WAV، FLAC، OGG یا MP3 است."
            )
        if arguments and arguments[0].casefold() == "hrtf":
            if effect_profile is not None:
                return AttachmentProcessingResult(
                    message="انتخاب 3D/8D با حالت HRTF هم‌زمان قابل استفاده نیست."
                )
            if is_owner is not True:
                return AttachmentProcessingResult(
                    message="پردازش HRTF فقط برای مالک ربات فعال است."
                )
            if not isinstance(hrtf_sofa_path, (str, Path)) or not str(hrtf_sofa_path).strip():
                return AttachmentProcessingResult(
                    message="فایل HRTF محلی تنظیم نشده است؛ متغیر EL_AI_HRTF_SOFA_PATH را در محیط اجرای محلی تنظیم کن."
                )
            if len(arguments) > 3:
                return AttachmentProcessingResult(
                    message="روش استفاده: /spatial hrtf [مدت چرخش] [زاویه ارتفاع]"
                )
            try:
                rotation_seconds = float(arguments[1]) if len(arguments) >= 2 else 8.0
                elevation_degrees = float(arguments[2]) if len(arguments) == 3 else 0.0
                hrtf_config = HRTFConfig(
                    rotation_seconds=rotation_seconds,
                    elevation_degrees=elevation_degrees,
                    max_duration_seconds=90.0,
                    max_input_bytes=MAX_TELEGRAM_DOWNLOAD_BYTES,
                    max_output_bytes=MAX_TELEGRAM_DOWNLOAD_BYTES,
                    max_sofa_bytes=256 * 1024 * 1024,
                    max_hrir_memory_bytes=256 * 1024 * 1024,
                )
                hrtf_config.validate()
            except (ValueError, SpatialAudioError):
                return AttachmentProcessingResult(
                    message="پارامترهای HRTF معتبر نیستند. مدت چرخش: ۰٫۵ تا ۱۲۰ ثانیه؛ ارتفاع: ۹۰- تا ۹۰ درجه."
                )
            try:
                output = process_hrtf_audio_bytes(payload, hrtf_sofa_path, hrtf_config)
            except SpatialAudioError:
                return AttachmentProcessingResult(
                    message=(
                        "پردازش HRTF انجام نشد. فایل SOFA باید از نوع SimpleFreeFieldHRIR و "
                        "دارای دو کانال گوش باشد؛ وابستگی‌های [hrtf] نیز باید نصب باشند. "
                        "سقف تلگرام: ۲۰ مگابایت و ۹۰ ثانیه."
                    )
                )
            return _document_result(
                output,
                filename=f"hrtf-{update_id}.wav",
                caption="نسخهٔ HRTF فضایی · WAV",
            )
        if effect_profile is not None and arguments:
            return AttachmentProcessingResult(
                message="برای استفاده از preset انتخاب‌شده، پارامترهای دستی /spatial را هم‌زمان نفرست."
            )
        if len(arguments) > 2:
            return AttachmentProcessingResult(
                message="روش استفاده: /spatial [مدت چرخش برحسب ثانیه] [شدت بازتاب از ۰ تا ۰٫۳۵]"
            )
        try:
            if effect_profile is not None:
                rotation_seconds, wet, _profile_label = _SPATIAL_AUDIO_PRESETS[effect_profile]
            else:
                rotation_seconds = float(arguments[0]) if arguments else 8.0
                wet = float(arguments[1]) if len(arguments) == 2 else 0.12
            spatial_config = SpatialAudioConfig(
                rotation_seconds=rotation_seconds,
                wet=wet,
                max_duration_seconds=90.0,
            )
            spatial_config.validate()
        except (ValueError, SpatialAudioError):
            return AttachmentProcessingResult(
                message="پارامترها معتبر نیستند. مدت چرخش: ۰٫۵ تا ۱۲۰ ثانیه؛ شدت بازتاب: ۰ تا ۰٫۳۵."
            )
        try:
            output = process_spatial_audio_bytes(payload, spatial_config)
        except SpatialAudioError:
            return AttachmentProcessingResult(
                message=(
                    "پردازش صوت انجام نشد. قالب/کُدک باید توسط SoundFile یا PyAV پشتیبانی شود؛ "
                    "مدت حداکثر ۹۰ ثانیه و حجم ورودی حداکثر ۲۰ مگابایت است."
                )
            )
        if effect_profile is not None:
            _rotation, _wet, profile_label = _SPATIAL_AUDIO_PRESETS[effect_profile]
            return _document_result(
                output,
                filename=f"spatial-{effect_profile}-{update_id}.wav",
                caption=f"نسخهٔ {profile_label} فضایی · WAV",
            )
        return _document_result(
            output,
            filename=f"spatial-{update_id}.wav",
            caption="نسخهٔ Stereo فضایی · WAV",
        )

    if command == "/analyze":
        if kind == "pdf":
            try:
                extracted, page_count = extract_pdf_text(
                    payload, max_chars=MAX_ANALYSIS_TEXT_CHARS
                )
            except PdfToolError:
                return AttachmentProcessingResult(
                    message="ساختار PDF معتبر یا قابل‌استخراج نیست؛ فایل رمزگذاری‌شده یا دارای محتوای فعال پذیرفته نمی‌شود."
                )
            if not extracted.strip():
                return AttachmentProcessingResult(
                    message=f"PDF معتبر است و {page_count} صفحه دارد، اما متن قابل‌استخراجی پیدا نشد. احتمالاً سند اسکن‌شده است و OCR مستقیم PDF در این مسیر فعال نیست."
                )
            suffix = "\\n\\n(متن برای رعایت سقف پیام محدود شده است.)" if len(extracted) >= MAX_ANALYSIS_TEXT_CHARS else ""
            return AttachmentProcessingResult(
                message=f"گزارش استخراج PDF\\nتعداد صفحات: {page_count}\\nمتن استخراج‌شده:\\n{extracted}{suffix}"
            )
        if kind in {"png", "jpeg", "gif", "webp"}:
            try:
                extracted = extract_text_ocr(payload, languages="fas+eng")
            except OcrNotConfigured:
                return AttachmentProcessingResult(
                    message="OCR در این runtime آماده نیست؛ نصب Tesseract و داده‌های زبان فارسی/انگلیسی لازم است."
                )
            except ImageToolError:
                return AttachmentProcessingResult(
                    message="تصویر معتبر نیست یا از محدودیت‌های امن OCR عبور کرده است."
                )
            if not extracted:
                return AttachmentProcessingResult(message="متنی برای استخراج از تصویر پیدا نشد.")
            return AttachmentProcessingResult(
                message="گزارش استخراج تصویر (OCR)\\n" + extracted[:MAX_ANALYSIS_TEXT_CHARS]
            )
        if kind == "text":
            try:
                extracted = payload.decode("utf-8-sig")
            except UnicodeDecodeError:
                return AttachmentProcessingResult(message="فایل متنی UTF-8 معتبر نیست.")
            cleaned = "".join(
                character for character in extracted
                if character in "\\n\\r\\t" or ord(character) >= 32 and ord(character) != 127
            ).strip()
            if not cleaned:
                return AttachmentProcessingResult(message="فایل متنی خالی است.")
            clipped = cleaned[:MAX_ANALYSIS_TEXT_CHARS]
            suffix = "\\n\\n(ادامهٔ متن به‌دلیل محدودیت طول نمایش داده نشد.)" if len(cleaned) > len(clipped) else ""
            return AttachmentProcessingResult(
                message=f"گزارش فایل متنی\\nحجم: {len(payload):,} بایت\\nتعداد نویسه: {len(cleaned):,}\\nمتن:\\n{clipped}{suffix}"
            )
        if kind == "zip":
            try:
                return AttachmentProcessingResult(message=_zip_summary(payload))
            except ArchiveToolError:
                return AttachmentProcessingResult(
                    message="ساختار ZIP معتبر نیست یا از محدودیت‌های امنیتی پردازش خارج است."
                )
        return AttachmentProcessingResult(
            message="تحلیل محتوایی این قالب هنوز پشتیبانی نمی‌شود. قالب‌های فعلی تحلیل: PDF متنی، تصویر دارای متن، فایل UTF-8 و ZIP."
        )

    if command == "/zipinfo" or (command is None and kind == "zip"):
        try:
            return AttachmentProcessingResult(message=_zip_summary(payload))
        except ArchiveToolError:
            return AttachmentProcessingResult(
                message="ساختار ZIP معتبر نیست یا از محدودیت‌های امنیتی پردازش خارج است."
            )

    if command == "/pdfcompress" or (command is None and kind == "pdf"):
        if kind != "pdf":
            return AttachmentProcessingResult(
                message="فرمان /pdfcompress فقط برای فایل PDF معتبر است."
            )
        try:
            output = compress_pdf(payload)
        except PdfToolError:
            return AttachmentProcessingResult(
                message="ساختار PDF معتبر نیست یا از محدودیت‌های اندازه/تعداد صفحه خارج است."
            )
        if len(output) >= len(payload):
            return AttachmentProcessingResult(
                message="فشرده‌سازی انجام شد، اما حجم فایل کمتر نشد؛ نسخهٔ اصلی حفظ شد."
            )
        return _document_result(
            output,
            filename=f"compressed-{update_id}.pdf",
            caption="نسخهٔ فشرده‌شدهٔ PDF",
        )

    if command in {"/ocr", "/qr", "/gray", "/blur", "/sharpen", "/rotate", "/webp"} or (
        command is None and kind in {"png", "jpeg", "gif", "webp"}
    ):
        if kind not in {"png", "jpeg", "gif", "webp"}:
            return AttachmentProcessingResult(
                message="این فرمان فقط برای فایل تصویری پشتیبانی‌شده است."
            )
        if command in {"/gray", "/blur", "/sharpen"}:
            filter_name = "grayscale" if command == "/gray" else command[1:]
            try:
                output = apply_image_filter(payload, filter_name)
            except ImageToolError:
                return AttachmentProcessingResult(
                    message="تصویر قابل پردازش نیست یا از محدودیت‌های ایمنی خارج است."
                )
            return _document_result(
                output,
                filename=f"edited-{update_id}.png",
                caption="تصویر ویرایش‌شده",
            )
        if command == "/rotate":
            if len(arguments) != 1 or arguments[0] not in {"90", "180", "270"}:
                return AttachmentProcessingResult(
                    message="روش استفاده در کپشن فایل: /rotate 90 یا /rotate 180 یا /rotate 270"
                )
            try:
                output = rotate_image(payload, int(arguments[0]))
            except ImageToolError:
                return AttachmentProcessingResult(
                    message="تصویر قابل چرخش نیست یا از محدودیت‌های ایمنی خارج است."
                )
            return _document_result(
                output,
                filename=f"rotated-{update_id}.png",
                caption="تصویر چرخانده‌شده",
            )
        if command == "/webp":
            if kind != "gif":
                return AttachmentProcessingResult(
                    message="فرمان /webp فقط برای GIF متحرک پشتیبانی می‌شود."
                )
            try:
                output = gif_to_animated_webp(payload)
            except ImageToolError:
                return AttachmentProcessingResult(
                    message="GIF معتبر نیست یا از سقف فریم/مدت/پیکسل خارج است."
                )
            return _document_result(
                output,
                filename=f"animation-{update_id}.webp",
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
                response = "\n".join(lines)
            return AttachmentProcessingResult(message=response)
        try:
            extracted = extract_text_ocr(payload, languages="fas+eng")
        except OcrNotConfigured:
            response = "OCR در این اجرا آماده نیست؛ نصب Tesseract و دادهٔ زبان فارسی/انگلیسی لازم است."
        except ImageToolError:
            response = "تصویر قابل OCR نیست یا پردازش از سقف زمانی/اندازه عبور کرد."
        else:
            response = (
                f"متن استخراج‌شده از تصویر:\n{extracted[:3500]}"
                if extracted
                else "متنی برای OCR پیدا نشد. برای خواندن QR یا بارکد، فایل را با کپشن /qr بفرست."
            )
        return AttachmentProcessingResult(message=response)

    return AttachmentProcessingResult(
        message=(
            "فایل دریافت شد، اما نوع آن با فرمان انتخابی سازگار نیست. "
            "قابلیت‌ها: /zipinfo، /pdfcompress، /ocr، /qr، /gray، /blur، /sharpen، /rotate 90 و /webp."
        )
    )


async def process_telegram_attachment(
    api: Any,
    store: DeliveryStore,
    *,
    update_id: int,
    chat_id: int,
    message: dict[str, Any],
    hrtf_sofa_path: str | Path | None = None,
    is_owner: bool = False,
) -> str:
    """Download and process one bounded Telegram document, photo or audio attachment."""
    document_meta = message.get("document")
    photo_meta = message.get("photo")
    audio_meta = message.get("audio")
    voice_meta = message.get("voice")
    processing_caption = message.get("caption")

    audio_fields = [item for item in (audio_meta, voice_meta) if item is not None]
    non_audio_fields = [item for item in (document_meta, photo_meta) if item is not None]
    if audio_fields:
        if len(audio_fields) != 1 or non_audio_fields:
            return await send_update_response(
                api, store, update_id=update_id, chat_id=chat_id,
                response="فقط یک فایل صوتی یا یک فایل/تصویر را در هر پیام ارسال کن.",
            )
        media = audio_fields[0]
        audio_command, _audio_arguments = _caption_command(processing_caption)
        if audio_command is None:
            # Telegram audio and voice fields are explicit requests for this effect.
            # Ordinary descriptive captions do not disable the audio processing path.
            processing_caption = "/spatial"
    else:
        if len(non_audio_fields) != 1:
            return await send_update_response(
                api, store, update_id=update_id, chat_id=chat_id,
                response="فقط یک فایل یا تصویر را در هر پیام ارسال کن.",
            )
        media = document_meta if document_meta is not None else photo_meta
        if isinstance(media, list):
            usable_photos = [item for item in media if isinstance(item, dict)]
            media = max(
                usable_photos,
                key=lambda item: (
                    item.get("file_size") if isinstance(item.get("file_size"), int) else 0,
                    item.get("width") if isinstance(item.get("width"), int) else 0,
                    item.get("height") if isinstance(item.get("height"), int) else 0,
                ),
                default=None,
            )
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

    command, _arguments = _caption_command(processing_caption)
    if command is not None and command not in _SUPPORTED_COMMANDS:
        return await send_update_response(
            api, store, update_id=update_id, chat_id=chat_id,
            response="دستور پیوست ناشناخته است. از /help برای دیدن فرمان‌های فایل استفاده کن.",
        )

    payload = await api.download_file(
        file_id,
        max_bytes=MAX_TELEGRAM_DOWNLOAD_BYTES,
    )
    if not isinstance(payload, bytes) or not payload:
        raise TelegramAPIError("Telegram file download returned an empty payload")
    if len(payload) > MAX_TELEGRAM_DOWNLOAD_BYTES:
        raise TelegramAPIError("Telegram file download exceeded the configured limit")

    result = process_attachment_bytes(
        payload,
        update_id=update_id,
        caption=processing_caption,
        hrtf_sofa_path=hrtf_sofa_path,
        is_owner=is_owner,
    )
    if result.document is not None:
        return await send_update_document(
            api,
            store,
            update_id=update_id,
            chat_id=chat_id,
            document=result.document,
            filename=result.filename or f"output-{update_id}.bin",
            caption=result.caption or "فایل پردازش‌شده",
        )
    return await send_update_response(
        api,
        store,
        update_id=update_id,
        chat_id=chat_id,
        response=result.message or "پردازش فایل به نتیجه‌ای نرسید.",
    )
