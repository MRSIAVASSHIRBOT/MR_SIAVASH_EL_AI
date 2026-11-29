from __future__ import annotations

from datetime import date
from io import BytesIO

import pytest
from PIL import Image
from pypdf import PdfWriter

from el_ai.telegram.media_ingress import MediaProcessingResult, process_private_media


class FakeTelegramAPI:
    def __init__(self, payload: bytes):
        self.payload = payload
        self.downloads = []

    async def get_file(self, file_id: str, *, max_bytes: int):
        assert file_id == "opaque-file-id"
        assert max_bytes == 20_000_000
        return type("FileInfo", (), {"file_path": "documents/opaque.pdf", "file_size": len(self.payload)})()

    async def download_file(self, file_path: str, *, max_bytes: int, expected_size=None):
        self.downloads.append(file_path)
        assert file_path == "documents/opaque.pdf"
        assert max_bytes == 20_000_000
        if expected_size is not None:
            assert expected_size == len(self.payload)
        return self.payload


def _pdf() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def _png() -> bytes:
    output = BytesIO()
    Image.new("RGB", (32, 32), "blue").save(output, format="PNG")
    return output.getvalue()


@pytest.mark.asyncio
async def test_pdf_info_uses_only_private_document_bytes():
    payload = _pdf()
    api = FakeTelegramAPI(payload)
    message = {
        "chat": {"id": 900, "type": "private"},
        "from": {"id": 123},
        "caption": "/pdf info",
        "document": {
            "file_id": "opaque-file-id",
            "file_size": len(payload),
            "mime_type": "application/pdf",
        },
    }
    result = await process_private_media(api, message)
    assert result.document is None
    assert "تعداد صفحه: 1" in result.text
    assert api.downloads == ["documents/opaque.pdf"]


@pytest.mark.asyncio
async def test_pdf_compress_returns_in_memory_safe_document():
    payload = _pdf()
    result = await process_private_media(
        FakeTelegramAPI(payload),
        {
            "chat": {"id": 900, "type": "private"},
            "from": {"id": 123},
            "caption": "/pdf compress",
            "document": {"file_id": "opaque-file-id", "file_size": len(payload)},
        },
    )
    assert result.filename == "compressed.pdf"
    assert result.document.startswith(b"%PDF-")


@pytest.mark.asyncio
async def test_image_rotate_and_qr_commands_are_explicit_and_private():
    png = _png()
    rotated = await process_private_media(
        FakeTelegramAPI(png),
        {
            "chat": {"id": 900, "type": "private"},
            "from": {"id": 123},
            "caption": "/img rotate 90",
            "photo": {"file_id": "opaque-file-id", "file_size": len(png), "width": 32, "height": 32},
        },
    )
    assert rotated.filename == "edited-image.png"
    assert rotated.document.startswith(b"\x89PNG")

    no_command = await process_private_media(
        FakeTelegramAPI(png),
        {
            "chat": {"id": 900, "type": "private"},
            "from": {"id": 123},
            "photo": {"file_id": "opaque-file-id", "file_size": len(png), "width": 32, "height": 32},
        },
    )
    assert "/qr" in no_command.text
    assert no_command.document is None


@pytest.mark.asyncio
async def test_group_and_public_access_are_rejected_before_any_download():
    api = FakeTelegramAPI(_pdf())
    group = await process_private_media(
        api,
        {
            "chat": {"id": -900, "type": "group"},
            "from": {"id": 123},
            "caption": "/pdf info",
            "document": {"file_id": "opaque-file-id"},
        },
    )
    assert api.downloads == []
    with pytest.raises(ValueError):
        await process_private_media(
            api,
            {
                "chat": {"id": -900, "type": "group"},
                "from": {"id": 123},
                "caption": "/pdf info",
                "document": {"file_id": "opaque-file-id"},
            },
        )


@pytest.mark.asyncio
async def test_file_size_mismatch_fails_without_payload_processing():
    api = FakeTelegramAPI(_pdf())
    result = await process_private_media(
        api,
        {
            "chat": {"id": 900, "type": "private"},
            "from": {"id": 123},
            "caption": "/pdf info",
            "document": {"file_id": "opaque-file-id", "file_size": 10},
        },
    )
    assert result.document is None
    assert "دریافت فایل" in result.text


@pytest.mark.asyncio
async def test_unsupported_caption_does_not_trigger_automatic_processing():
    api = FakeTelegramAPI(_png())
    result = await process_private_media(
        api,
        {
            "chat": {"id": 900, "type": "private"},
            "from": {"id": 123},
            "caption": "لطفا این تصویر را بخوان",
            "photo": {"file_id": "opaque-file-id", "file_size": len(api.payload), "width": 32, "height": 32},
        },
    )
    assert result.document is None
    assert result.text.startswith("پردازش فایل")
    assert api.downloads == []
