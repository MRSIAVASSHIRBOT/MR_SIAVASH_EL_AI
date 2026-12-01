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


def test_pure_attachment_processor_accepts_m4a_audio_for_spatial_effect(monkeypatch):
    from el_ai.telegram import file_processing

    m4a = b"\x00\x00\x00\x18ftypM4A " + b"\x00" * 16
    wav = (
        b"RIFF" + (36).to_bytes(4, "little") + b"WAVEfmt "
        + b"\x10\x00\x00\x00\x01\x00\x02\x00"
        + (16_000).to_bytes(4, "little") + (64_000).to_bytes(4, "little")
        + b"\x04\x00\x10\x00data\x00\x00\x00\x00"
    )
    monkeypatch.setattr(
        file_processing,
        "process_spatial_audio_bytes",
        lambda _payload, _config: wav,
    )

    result = process_attachment_bytes(m4a, update_id=205, caption="/spatial")

    assert result.document == wav
    assert result.filename == "spatial-205.wav"
    assert result.caption == "نسخهٔ Stereo فضایی · WAV"



@pytest.mark.parametrize(
    ("profile", "rotation_seconds", "wet", "filename", "caption"),
    [
        ("3d", 12.0, 0.08, "spatial-3d-301.wav", "نسخهٔ سه‌بعدی فضایی · WAV"),
        ("8d", 6.0, 0.22, "spatial-8d-302.wav", "نسخهٔ هشت‌بعدی فضایی · WAV"),
    ],
)
def test_process_attachment_applies_the_selected_spatial_audio_preset(
    monkeypatch, profile, rotation_seconds, wet, filename, caption
):
    from el_ai.telegram import file_processing
    from el_ai.media.spatial_audio import SpatialAudioConfig

    source = b"ID3" + b"bounded-audio-fixture"
    wav = (
        b"RIFF" + (36).to_bytes(4, "little") + b"WAVEfmt "
        + b"\x10\x00\x00\x00\x01\x00\x02\x00"
        + (16_000).to_bytes(4, "little") + (64_000).to_bytes(4, "little")
        + b"\x04\x00\x10\x00data\x00\x00\x00\x00"
    )
    observed = {}

    def fake_process(payload, config):
        observed["payload"] = payload
        observed["config"] = config
        return wav

    monkeypatch.setattr(file_processing, "process_spatial_audio_bytes", fake_process)

    result = process_attachment_bytes(
        source,
        update_id=301 if profile == "3d" else 302,
        caption="/spatial",
        effect_profile=profile,
    )

    assert result.document == wav
    assert result.filename == filename
    assert result.caption == caption
    assert observed["payload"] == source
    assert isinstance(observed["config"], SpatialAudioConfig)
    assert observed["config"].rotation_seconds == rotation_seconds
    assert observed["config"].wet == wet
    assert observed["config"].max_duration_seconds == 90.0


def test_process_attachment_rejects_an_unknown_spatial_audio_preset():
    result = process_attachment_bytes(
        b"ID3" + b"bounded-audio-fixture",
        update_id=303,
        caption="/spatial",
        effect_profile="16d",
    )

    assert result.document is None
    assert "انتخاب" in result.message
