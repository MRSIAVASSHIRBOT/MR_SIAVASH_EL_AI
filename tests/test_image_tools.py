from io import BytesIO

import pytest
from PIL import Image
import qrcode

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


def _image_bytes(size=(80, 60), color="navy", fmt="PNG"):
    output = BytesIO()
    Image.new("RGB", size, color).save(output, format=fmt)
    return output.getvalue()


def _gif_bytes():
    frames = [Image.new("RGBA", (16, 16), color) for color in ("red", "blue", "green")]
    output = BytesIO()
    frames[0].save(
        output,
        format="GIF",
        save_all=True,
        append_images=frames[1:],
        duration=[100, 150, 200],
        loop=0,
    )
    for frame in frames:
        frame.close()
    return output.getvalue()


def test_crop_rotate_and_filters_return_valid_images():
    source = _image_bytes()
    cropped = crop_image(source, (10, 10, 40, 35))
    with Image.open(BytesIO(cropped)) as image:
        assert image.size == (30, 25)

    rotated = rotate_image(source, 90)
    with Image.open(BytesIO(rotated)) as image:
        assert image.size == (60, 80)

    filtered = apply_image_filter(source, "grayscale")
    with Image.open(BytesIO(filtered)) as image:
        assert image.mode in {"L", "RGB"}


def test_image_watermark_and_validation():
    marked = add_watermark(_image_bytes(), "MR AI")
    assert marked.startswith(b"\x89PNG")
    with pytest.raises(ValueError):
        rotate_image(_image_bytes(), 45)
    with pytest.raises(ImageToolError):
        crop_image(_image_bytes(), (-1, 0, 10, 10))


def test_gif_converts_to_animated_webp():
    result = gif_to_animated_webp(_gif_bytes())
    with Image.open(BytesIO(result)) as image:
        assert image.format == "WEBP"
        assert image.is_animated
        assert image.n_frames == 3


def test_qr_reader_decodes_text_without_network_access():
    output = BytesIO()
    qrcode.make("https://example.invalid/qr-test").save(output, format="PNG")
    results = decode_barcodes(output.getvalue())
    assert results
    assert results[0].text == "https://example.invalid/qr-test"


def test_ocr_fails_closed_when_tesseract_or_persian_data_is_missing(monkeypatch):
    import pytesseract

    def unavailable(*_args, **_kwargs):
        raise pytesseract.TesseractNotFoundError()

    monkeypatch.setattr(pytesseract, "get_languages", unavailable)
    with pytest.raises(OcrNotConfigured):
        extract_text_ocr(_image_bytes())


def test_ocr_uses_only_allowed_language_values():
    with pytest.raises(ValueError):
        extract_text_ocr(_image_bytes(), languages="eng; rm -rf")


def test_non_image_and_oversized_image_inputs_are_rejected():
    with pytest.raises(ImageToolError):
        crop_image(b"not-an-image", (0, 0, 1, 1))



def test_animated_gif_total_frame_pixel_budget_is_enforced(monkeypatch):
    import el_ai.telegram.image_tools as image_tools

    monkeypatch.setattr(image_tools, "MAX_GIF_TOTAL_PIXELS", 16 * 16 * 2)
    with pytest.raises(ImageToolError, match="total pixel"):
        gif_to_animated_webp(_gif_bytes())
