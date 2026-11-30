from __future__ import annotations

from io import BytesIO
import zipfile

from PIL import Image
import pytest

from el_ai.telegram.file_processing import process_attachment_bytes


def _zip_payload() -> bytes:
    output = BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("reports/summary.txt", "safe content")
    return output.getvalue()


def _png_payload() -> bytes:
    output = BytesIO()
    image = Image.new("RGB", (4, 4), "white")
    image.save(output, format="PNG")
    image.close()
    return output.getvalue()


def test_pure_attachment_processor_returns_zip_summary_without_transport():
    result = process_attachment_bytes(_zip_payload(), update_id=201)
    assert result.document is None
    assert "reports/summary.txt" in result.message
    assert "اجرا یا روی سیستم استخراج نشد" in result.message


def test_pure_attachment_processor_returns_edited_png_without_telegram_client():
    result = process_attachment_bytes(
        _png_payload(),
        update_id=202,
        caption="/gray",
    )
    assert result.message is None
    assert result.filename == "edited-202.png"
    assert result.caption == "تصویر ویرایش‌شده"
    assert result.document.startswith(bytes.fromhex("89504e470d0a1a0a"))


@pytest.mark.parametrize(
    "payload,caption,expected",
    [
        (b"MZ" + b"\\x00" * 24, None, "پشتیبانی نمی‌شود"),
        (_zip_payload(), "/run", "ناشناخته"),
        (b"%PDF-1.7", "/pdfcompress", "PDF معتبر"),
        (_png_payload(), "/pdfcompress", "فقط برای فایل PDF"),
    ],
)
def test_pure_attachment_processor_rejects_unsupported_or_malformed_input(
    payload, caption, expected
):
    result = process_attachment_bytes(payload, update_id=203, caption=caption)
    assert result.document is None
    assert expected in result.message


def test_pure_attachment_processor_rejects_files_over_the_bridge_limit():
    result = process_attachment_bytes(b"x" * 20_000_001, update_id=204)
    assert result.document is None
    assert "۲۰ مگابایت" in result.message
