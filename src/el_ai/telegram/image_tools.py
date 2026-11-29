"""Bounded in-memory image editing, QR/barcode decoding, GIF and OCR primitives."""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
import warnings

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps, UnidentifiedImageError
import pytesseract
import zxingcpp

MAX_IMAGE_INPUT_BYTES = 20 * 1024 * 1024
MAX_IMAGE_OUTPUT_BYTES = 48 * 1024 * 1024
MAX_IMAGE_PIXELS = 20_000_000
MAX_GIF_FRAMES = 100
MAX_GIF_TOTAL_DURATION_MS = 180_000
MAX_GIF_TOTAL_PIXELS = 40_000_000
MAX_BARCODE_RESULTS = 20
MAX_OCR_TEXT_CHARS = 10_000
MAX_WATERMARK_CHARS = 80
_ALLOWED_IMAGE_FORMATS = frozenset({"JPEG", "PNG", "WEBP", "GIF", "BMP", "TIFF"})
_FILTERS = frozenset({"grayscale", "blur", "sharpen", "autocontrast"})


class ImageToolError(ValueError):
    """Raised when image input is invalid, unsafe or outside supported limits."""


class OcrNotConfigured(ImageToolError):
    """Raised when Tesseract or its Persian language data is unavailable."""


@dataclass(frozen=True, slots=True)
class BarcodeResult:
    text: str
    format: str


class _LimitedImageBuffer(BytesIO):
    def __init__(self, maximum_bytes: int) -> None:
        super().__init__()
        self._maximum_bytes = maximum_bytes

    def write(self, value: bytes) -> int:
        view = super().getbuffer()
        try:
            current_size = view.nbytes
        finally:
            view.release()
        if max(current_size, self.tell() + len(value)) > self._maximum_bytes:
            raise ImageToolError("Encoded image exceeds the output size limit")
        return super().write(value)


def _load_image(payload: bytes, *, allow_gif: bool = False) -> Image.Image:
    if not isinstance(payload, bytes):
        raise TypeError("Image payload must be bytes")
    if not 1 <= len(payload) <= MAX_IMAGE_INPUT_BYTES:
        raise ImageToolError("Image is empty or exceeds the input size limit")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(payload)) as source:
                image_format = source.format
                if image_format not in _ALLOWED_IMAGE_FORMATS:
                    raise ImageToolError("Image format is not supported")
                if image_format == "GIF" and not allow_gif:
                    # Single-frame editing is permitted, animation conversion is separate.
                    source.seek(0)
                width, height = source.size
                if (
                    isinstance(width, bool)
                    or isinstance(height, bool)
                    or not isinstance(width, int)
                    or not isinstance(height, int)
                    or width <= 0
                    or height <= 0
                    or width * height > MAX_IMAGE_PIXELS
                ):
                    raise ImageToolError("Image dimensions exceed the pixel limit")
                source.load()
                oriented = ImageOps.exif_transpose(source)
                try:
                    normalized = oriented.convert("RGBA" if "A" in oriented.getbands() else "RGB")
                    try:
                        return normalized.copy()
                    finally:
                        normalized.close()
                finally:
                    if oriented is not source:
                        oriented.close()
    except ImageToolError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ImageToolError("Image is malformed or exceeds decoder safety limits") from exc


def _encode_image(image: Image.Image, *, output_format: str = "PNG") -> bytes:
    if output_format not in {"PNG", "WEBP", "JPEG"}:
        raise ValueError("Image output format is not supported")
    output = _LimitedImageBuffer(MAX_IMAGE_OUTPUT_BYTES)
    try:
        if output_format == "JPEG" and image.mode not in {"RGB", "L"}:
            image = image.convert("RGB")
        image.save(output, format=output_format, optimize=True)
    except (OSError, ValueError) as exc:
        raise ImageToolError("Edited image could not be encoded") from exc
    result = output.getvalue()
    if not result or len(result) > MAX_IMAGE_OUTPUT_BYTES:
        raise ImageToolError("Edited image exceeds the output size limit")
    return result


def crop_image(payload: bytes, box: tuple[int, int, int, int]) -> bytes:
    image = _load_image(payload)
    try:
        if (
            not isinstance(box, tuple)
            or len(box) != 4
            or any(isinstance(value, bool) or not isinstance(value, int) for value in box)
        ):
            raise ValueError("Crop box must contain four integer coordinates")
        left, top, right, bottom = box
        if not (0 <= left < right <= image.width and 0 <= top < bottom <= image.height):
            raise ImageToolError("Crop box is outside the image")
        cropped = image.crop(box)
        try:
            return _encode_image(cropped)
        finally:
            cropped.close()
    finally:
        image.close()


def rotate_image(payload: bytes, degrees: int) -> bytes:
    if isinstance(degrees, bool) or not isinstance(degrees, int) or degrees not in {90, 180, 270}:
        raise ValueError("Rotation must be 90, 180 or 270 degrees")
    image = _load_image(payload)
    try:
        rotated = image.rotate(degrees, expand=True)
        try:
            return _encode_image(rotated)
        finally:
            rotated.close()
    finally:
        image.close()


def apply_image_filter(payload: bytes, filter_name: str) -> bytes:
    if not isinstance(filter_name, str) or filter_name not in _FILTERS:
        raise ValueError("Image filter is not supported")
    image = _load_image(payload)
    edited: Image.Image | None = None
    try:
        if filter_name == "grayscale":
            edited = ImageOps.grayscale(image)
        elif filter_name == "blur":
            edited = image.filter(ImageFilter.GaussianBlur(radius=2))
        elif filter_name == "sharpen":
            edited = image.filter(ImageFilter.UnsharpMask(radius=2, percent=140, threshold=3))
        else:
            edited = ImageOps.autocontrast(image)
        return _encode_image(edited)
    finally:
        if edited is not None:
            edited.close()
        image.close()


def add_watermark(payload: bytes, text: str) -> bytes:
    if (
        not isinstance(text, str)
        or not 1 <= len(text.strip()) <= MAX_WATERMARK_CHARS
        or any(ord(character) < 0x20 and character not in "\t" for character in text)
    ):
        raise ValueError("Watermark text must contain 1 to 80 printable characters")
    image = _load_image(payload)
    try:
        draw = ImageDraw.Draw(image)
        font = ImageFont.load_default()
        label = text.strip()
        bounds = draw.textbbox((0, 0), label, font=font)
        width = max(0, bounds[2] - bounds[0])
        height = max(0, bounds[3] - bounds[1])
        margin = max(4, min(image.size) // 40)
        x = max(margin, image.width - width - margin)
        y = max(margin, image.height - height - margin)
        draw.rectangle(
            (x - 3, y - 2, min(image.width, x + width + 3), min(image.height, y + height + 2)),
            fill=(0, 0, 0, 140) if image.mode == "RGBA" else (0, 0, 0),
        )
        try:
            draw.text((x, y), label, fill=(255, 255, 255), font=font)
            return _encode_image(image)
        except (UnicodeError, OSError, ValueError) as exc:
            raise ImageToolError("Watermark text is not supported by the configured font") from exc
    finally:
        image.close()


def gif_to_animated_webp(payload: bytes) -> bytes:
    if not isinstance(payload, bytes):
        raise TypeError("GIF payload must be bytes")
    if not 1 <= len(payload) <= MAX_IMAGE_INPUT_BYTES:
        raise ImageToolError("GIF is empty or exceeds the input size limit")
    frames: list[Image.Image] = []
    durations: list[int] = []
    total_duration = 0
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(payload)) as gif:
                if gif.format != "GIF":
                    raise ImageToolError("Input is not a GIF")
                frame_count = getattr(gif, "n_frames", 1)
                if not 2 <= frame_count <= MAX_GIF_FRAMES:
                    raise ImageToolError("GIF must contain 2 to 100 frames")
                total_pixels = 0
                for frame_index in range(frame_count):
                    gif.seek(frame_index)
                    width, height = gif.size
                    frame_pixels = width * height
                    total_pixels += frame_pixels
                    if (
                        width <= 0
                        or height <= 0
                        or frame_pixels > MAX_IMAGE_PIXELS
                        or total_pixels > MAX_GIF_TOTAL_PIXELS
                    ):
                        raise ImageToolError("GIF animation exceeds the total pixel limit")
                    gif.load()
                    frame = gif.convert("RGBA")
                    try:
                        duration = gif.info.get("duration", 100)
                        if isinstance(duration, bool) or not isinstance(duration, int):
                            duration = 100
                        duration = max(20, min(duration, 10_000))
                        total_duration += duration
                        if total_duration > MAX_GIF_TOTAL_DURATION_MS:
                            raise ImageToolError("GIF animation duration exceeds the limit")
                        frames.append(frame.copy())
                        durations.append(duration)
                    finally:
                        frame.close()
    except ImageToolError:
        raise
    except (
        UnidentifiedImageError,
        OSError,
        ValueError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ) as exc:
        raise ImageToolError("GIF is malformed or exceeds decoder safety limits") from exc

    output = _LimitedImageBuffer(MAX_IMAGE_OUTPUT_BYTES)
    try:
        frames[0].save(
            output,
            format="WEBP",
            save_all=True,
            append_images=frames[1:],
            duration=durations,
            loop=0,
            lossless=True,
            method=4,
        )
    except (OSError, ValueError) as exc:
        raise ImageToolError("Animated WebP could not be created") from exc
    finally:
        for frame in frames:
            frame.close()
    result = output.getvalue()
    if not result or len(result) > MAX_IMAGE_OUTPUT_BYTES:
        raise ImageToolError("Animated WebP exceeds the output size limit")
    return result


def decode_barcodes(payload: bytes) -> tuple[BarcodeResult, ...]:
    image = _load_image(payload)
    try:
        try:
            results = zxingcpp.read_barcodes(image)
        except Exception as exc:  # native decoder errors are intentionally sanitized
            raise ImageToolError("QR/barcode decoder failed") from exc
        decoded: list[BarcodeResult] = []
        for item in results[:MAX_BARCODE_RESULTS]:
            text = getattr(item, "text", None)
            barcode_format = getattr(item, "format", None)
            if not isinstance(text, str) or not text or len(text) > 4096:
                continue
            decoded.append(BarcodeResult(text=text, format=str(barcode_format)[:40]))
        return tuple(decoded)
    finally:
        image.close()


def extract_text_ocr(payload: bytes, *, languages: str = "fas+eng") -> str:
    if not isinstance(languages, str) or languages not in {"fas", "eng", "fas+eng"}:
        raise ValueError("Only Persian and English OCR language combinations are supported")
    image = _load_image(payload)
    try:
        try:
            available = set(pytesseract.get_languages(config=""))
        except (pytesseract.TesseractNotFoundError, OSError) as exc:
            raise OcrNotConfigured("Tesseract is not installed on this host") from exc
        required = set(languages.split("+"))
        if not required.issubset(available):
            raise OcrNotConfigured("Tesseract Persian/English trained data is not installed")
        try:
            text = pytesseract.image_to_string(
                image,
                lang=languages,
                config="--psm 6",
                timeout=12,
            )
        except pytesseract.TesseractNotFoundError as exc:
            raise OcrNotConfigured("Tesseract is not installed on this host") from exc
        except (pytesseract.TesseractError, RuntimeError) as exc:
            raise ImageToolError("OCR processing failed or exceeded its time limit") from exc
    finally:
        image.close()
    if not isinstance(text, str):
        raise ImageToolError("OCR returned an invalid result")
    if len(text) > MAX_OCR_TEXT_CHARS:
        text = text[:MAX_OCR_TEXT_CHARS]
    return text.strip()
