from __future__ import annotations

from io import BytesIO
import zipfile

from PIL import Image
import numpy as np
import pytest
import soundfile as sf

from el_ai.telegram.file_processing import (
    identify_attachment,
    process_attachment_bytes,
    process_telegram_attachment,
)


class MemoryDeliveryStore:
    """Small deterministic outbox double for file-processing tests."""

    def __init__(self) -> None:
        self.records: dict[int, dict[str, object]] = {}

    def prepare_update(self, update_id: int, chat_id: int, chunks: list[str]) -> str:
        current = self.records.get(update_id)
        if current is None:
            current = {
                "chat_id": chat_id,
                "chunks": tuple(chunks),
                "state": "pending",
                "chunk_states": ["pending"] * len(chunks),
            }
            self.records[update_id] = current
        elif current["chat_id"] != chat_id or current["chunks"] != tuple(chunks):
            raise ValueError("update contents changed")
        return str(current["state"])

    def begin_chunk(self, update_id: int, chunk_index: int) -> bool:
        record = self.records[update_id]
        states = record["chunk_states"]
        assert isinstance(states, list)
        if states[chunk_index] != "pending":
            return False
        states[chunk_index] = "sending"
        record["state"] = "in_progress"
        return True

    def mark_sent(self, update_id: int, chunk_index: int, message_id: int | None) -> None:
        record = self.records[update_id]
        states = record["chunk_states"]
        assert isinstance(states, list)
        states[chunk_index] = "sent"
        record["state"] = "sent"

    def mark_unknown(self, update_id: int, chunk_index: int) -> None:
        record = self.records[update_id]
        states = record["chunk_states"]
        assert isinstance(states, list)
        states[chunk_index] = "unknown"
        record["state"] = "quarantined"

    def mark_pending_after_rejection(self, update_id: int, chunk_index: int) -> None:
        record = self.records[update_id]
        states = record["chunk_states"]
        assert isinstance(states, list)
        states[chunk_index] = "pending"
        record["state"] = "pending"

    def chunk_states(self, update_id: int) -> tuple[tuple[str, int | None], ...]:
        record = self.records[update_id]
        states = record["chunk_states"]
        assert isinstance(states, list)
        return tuple((str(state), None) for state in states)


class FakeTelegramAPI:
    def __init__(self, payload: bytes) -> None:
        self.payload = payload
        self.download_calls: list[tuple[str, int]] = []
        self.messages: list[tuple[int, str]] = []
        self.documents: list[tuple[int, bytes, str, str]] = []

    async def download_file(self, file_id: str, *, max_bytes: int) -> bytes:
        self.download_calls.append((file_id, max_bytes))
        return self.payload

    async def send_message(self, chat_id: int, text: str) -> dict[str, int]:
        self.messages.append((chat_id, text))
        return {"message_id": len(self.messages)}

    async def send_document(
        self,
        chat_id: int,
        document: bytes,
        *,
        filename: str,
        caption: str | None = None,
    ) -> dict[str, int]:
        self.documents.append((chat_id, document, filename, caption or ""))
        return {"message_id": len(self.documents)}


def _zip_payload() -> bytes:
    output = BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("reports/summary.txt", "safe content")
    return output.getvalue()


def _wav_payload(duration_seconds: float = 1.0) -> bytes:
    sample_rate = 16_000
    time_axis = np.arange(int(sample_rate * duration_seconds), dtype=np.float32) / sample_rate
    samples = (0.15 * np.sin(2 * np.pi * 440 * time_axis)).astype(np.float32)
    output = BytesIO()
    sf.write(output, samples, sample_rate, format="WAV", subtype="PCM_16")
    return output.getvalue()


def _png_payload() -> bytes:
    output = BytesIO()
    image = Image.new("RGB", (4, 4), "white")
    image.save(output, format="PNG")
    image.close()
    return output.getvalue()


def test_identify_attachment_uses_file_signatures_not_extensions():
    assert identify_attachment(_zip_payload()) == "zip"
    assert identify_attachment(b"%PDF-1.7") == "pdf"
    assert identify_attachment(_png_payload()) == "png"
    assert identify_attachment(b"not-a-real-pdf.exe") == "text"
    assert identify_attachment(b"") is None


@pytest.mark.asyncio
async def test_zip_document_returns_bounded_listing_without_extracting():
    payload = _zip_payload()
    api = FakeTelegramAPI(payload)
    store = MemoryDeliveryStore()
    result = await process_telegram_attachment(
        api,
        store,
        update_id=101,
        chat_id=900,
        message={
            "document": {"file_id": "file-zip-1", "file_size": len(payload)},
            "caption": "/zipinfo",
        },
    )
    assert result == "delivered"
    assert api.download_calls == [("file-zip-1", 20_000_000)]
    assert len(api.messages) == 1
    assert "reports/summary.txt" in api.messages[0][1]
    assert "اجرا یا روی سیستم استخراج نشد" in api.messages[0][1]
    assert not api.documents


@pytest.mark.asyncio
async def test_image_gray_caption_returns_signature_checked_png_document():
    payload = _png_payload()
    api = FakeTelegramAPI(payload)
    store = MemoryDeliveryStore()
    result = await process_telegram_attachment(
        api,
        store,
        update_id=102,
        chat_id=900,
        message={
            "photo": {"file_id": "photo-1", "file_size": len(payload)},
            "caption": "/gray",
        },
    )
    assert result == "delivered"
    assert len(api.documents) == 1
    chat_id, output, filename, caption = api.documents[0]
    assert chat_id == 900
    assert output.startswith(bytes.fromhex("89504e470d0a1a0a"))
    assert filename == "edited-102.png"
    assert caption == "تصویر ویرایش‌شده"


@pytest.mark.asyncio
async def test_oversized_metadata_is_rejected_before_download():
    api = FakeTelegramAPI(b"%PDF-1.7")
    store = MemoryDeliveryStore()
    result = await process_telegram_attachment(
        api,
        store,
        update_id=103,
        chat_id=900,
        message={"document": {"file_id": "large-file", "file_size": 20_000_001}},
    )
    assert result == "delivered"
    assert api.download_calls == []
    assert "۲۰ مگابایت" in api.messages[0][1]


@pytest.mark.asyncio
async def test_unknown_binary_file_is_not_executed_or_forwarded():
    api = FakeTelegramAPI(b"MZ" + b"\x00" * 40)
    store = MemoryDeliveryStore()
    result = await process_telegram_attachment(
        api,
        store,
        update_id=104,
        chat_id=900,
        message={"document": {"file_id": "unknown-file", "file_size": 42}},
    )
    assert result == "delivered"
    assert api.messages
    assert "اجرا نمی‌شوند" in api.messages[0][1]
    assert not api.documents


@pytest.mark.asyncio
async def test_pdf_command_does_not_process_non_pdf_input():
    api = FakeTelegramAPI(_png_payload())
    store = MemoryDeliveryStore()
    result = await process_telegram_attachment(
        api,
        store,
        update_id=105,
        chat_id=900,
        message={
            "document": {"file_id": "photo-as-pdf", "file_size": len(api.payload)},
            "caption": "/pdfcompress",
        },
    )
    assert result == "delivered"
    assert not api.documents
    assert "PDF" in api.messages[0][1]


@pytest.mark.asyncio
async def test_unknown_caption_command_is_rejected_without_processing():
    payload = _zip_payload()
    api = FakeTelegramAPI(payload)
    store = MemoryDeliveryStore()
    result = await process_telegram_attachment(
        api,
        store,
        update_id=106,
        chat_id=900,
        message={
            "document": {"file_id": "file-zip-2", "file_size": len(payload)},
            "caption": "/run",
        },
    )
    assert result == "delivered"
    assert "ناشناخته" in api.messages[0][1]
    assert not api.download_calls
    assert not api.documents


@pytest.mark.asyncio
async def test_zip_inspection_rejects_path_traversal_archive():
    output = BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("../escape.txt", "bad")
    payload = output.getvalue()
    api = FakeTelegramAPI(payload)
    store = MemoryDeliveryStore()
    result = await process_telegram_attachment(
        api,
        store,
        update_id=107,
        chat_id=900,
        message={"document": {"file_id": "unsafe-zip", "file_size": len(payload)}},
    )
    assert result == "delivered"
    assert "ساختار ZIP معتبر نیست" in api.messages[0][1]
    assert not api.documents



def test_identify_wav_attachment_by_riff_wave_signature():
    assert identify_attachment(_wav_payload()) == "wav"


@pytest.mark.asyncio
async def test_audio_field_is_spatialized_and_returned_as_wav_document():
    payload = _wav_payload()
    api = FakeTelegramAPI(payload)
    store = MemoryDeliveryStore()
    result = await process_telegram_attachment(
        api,
        store,
        update_id=108,
        chat_id=900,
        message={
            "audio": {"file_id": "audio-1", "file_size": len(payload)},
            "caption": "my recording",
        },
    )
    assert result == "delivered"
    assert len(api.documents) == 1
    chat_id, output, filename, caption = api.documents[0]
    assert chat_id == 900
    assert output.startswith(b"RIFF") and output[8:12] == b"WAVE"
    assert filename == "spatial-108.wav"
    assert caption == "نسخهٔ Stereo فضایی · WAV"


@pytest.mark.asyncio
async def test_document_audio_requires_explicit_spatial_caption():
    payload = _wav_payload()
    api = FakeTelegramAPI(payload)
    store = MemoryDeliveryStore()
    result = await process_telegram_attachment(
        api,
        store,
        update_id=109,
        chat_id=900,
        message={
            "document": {"file_id": "audio-document", "file_size": len(payload)},
            "caption": "/spatial 4 0.2",
        },
    )
    assert result == "delivered"
    assert len(api.documents) == 1
    assert api.documents[0][2] == "spatial-109.wav"


def test_spatial_command_rejects_non_audio_attachment():
    result = process_attachment_bytes(_png_payload(), update_id=110, caption="/spatial")
    assert result.document is None
    assert "/spatial" in (result.message or "")



def test_spatial_command_rejects_out_of_range_parameters():
    result = process_attachment_bytes(
        _wav_payload(),
        update_id=111,
        caption="/spatial 4 0.8",
    )
    assert result.document is None
    assert "پارامترها معتبر نیستند" in (result.message or "")


def test_spatial_command_rejects_non_numeric_parameters():
    result = process_attachment_bytes(
        _wav_payload(),
        update_id=112,
        caption="/spatial fast",
    )
    assert result.document is None
    assert "پارامترها معتبر نیستند" in (result.message or "")



@pytest.mark.asyncio
async def test_voice_field_is_spatialized_and_returned_as_wav_document():
    payload = _wav_payload()
    api = FakeTelegramAPI(payload)
    store = MemoryDeliveryStore()
    result = await process_telegram_attachment(
        api,
        store,
        update_id=113,
        chat_id=900,
        message={"voice": {"file_id": "voice-1", "file_size": len(payload)}},
    )
    assert result == "delivered"
    assert len(api.documents) == 1
    assert api.documents[0][2] == "spatial-113.wav"



def test_hrtf_attachment_is_owner_only_and_uses_configured_sofa(
    monkeypatch, tmp_path
):
    from el_ai.telegram import file_processing

    sofa_path = tmp_path / "owner-listener.sofa"
    sofa_path.write_bytes(b"SOFA")
    calls = []

    def fake_hrtf(payload, configured_path, config):
        calls.append((payload, configured_path, config))
        return b"RIFF" + b"\x00" * 8 + b"WAVE"

    monkeypatch.setattr(file_processing, "process_hrtf_audio_bytes", fake_hrtf)
    payload = _wav_payload()

    public_result = process_attachment_bytes(
        payload,
        update_id=114,
        caption="/spatial hrtf",
        hrtf_sofa_path=sofa_path,
        is_owner=False,
    )
    assert public_result.document is None
    assert "فقط برای مالک" in (public_result.message or "")
    assert not calls

    owner_result = process_attachment_bytes(
        payload,
        update_id=115,
        caption="/spatial hrtf 6 10",
        hrtf_sofa_path=sofa_path,
        is_owner=True,
    )
    assert owner_result.document == b"RIFF" + b"\x00" * 8 + b"WAVE"
    assert owner_result.filename == "hrtf-115.wav"
    assert calls[0][1] == sofa_path
    assert calls[0][2].rotation_seconds == 6.0
    assert calls[0][2].elevation_degrees == 10.0


def test_hrtf_attachment_rejects_missing_preconfigured_sofa(tmp_path):
    result = process_attachment_bytes(
        _wav_payload(),
        update_id=116,
        caption="/spatial hrtf",
        hrtf_sofa_path=None,
        is_owner=True,
    )
    assert result.document is None
    assert "EL_AI_HRTF_SOFA_PATH" in (result.message or "")


def test_analyze_extracts_bounded_utf8_text_without_executing_or_forwarding():
    payload = ("عنوان گزارش\n" + "متن آزمایشی " * 400).encode("utf-8")
    result = process_attachment_bytes(payload, update_id=201, caption="/analyze")
    assert result.document is None
    assert "گزارش فایل متنی" in (result.message or "")
    assert "عنوان گزارش" in (result.message or "")
    assert "محدودیت طول" in (result.message or "")


def test_analyze_pdf_uses_validated_extractor_and_bounds_output(monkeypatch):
    from el_ai.telegram import file_processing

    calls = []

    def fake_extract(payload, *, max_chars):
        calls.append((payload, max_chars))
        return "متن صفحهٔ اول", 4

    monkeypatch.setattr(file_processing, "extract_pdf_text", fake_extract)
    result = process_attachment_bytes(b"%PDF-1.7 synthetic", update_id=202, caption="/analyze")
    assert calls == [(b"%PDF-1.7 synthetic", file_processing.MAX_ANALYSIS_TEXT_CHARS)]
    assert "تعداد صفحات: 4" in (result.message or "")
    assert "متن صفحهٔ اول" in (result.message or "")


def test_analyze_image_uses_persian_and_english_ocr(monkeypatch):
    from el_ai.telegram import file_processing

    calls = []
    monkeypatch.setattr(
        file_processing,
        "extract_text_ocr",
        lambda payload, *, languages: calls.append((payload, languages)) or "متن OCR",
    )
    result = process_attachment_bytes(_png_payload(), update_id=203, caption="/analyze")
    assert calls == [(_png_payload(), "fas+eng")]
    assert "گزارش استخراج تصویر" in (result.message or "")
    assert "متن OCR" in (result.message or "")


def test_analyze_rejects_unknown_binary_payload():
    result = process_attachment_bytes(b"MZ" + b"\\x00" * 64, update_id=204, caption="/analyze")
    assert "پشتیبانی نمی‌شود" in (result.message or "")
