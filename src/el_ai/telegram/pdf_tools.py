"""Bounded in-memory PDF merge, split and compression primitives."""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from typing import Iterable

from pypdf import PdfReader, PdfWriter

MAX_PDF_INPUT_BYTES = 25 * 1024 * 1024
MAX_PDF_OUTPUT_BYTES = 48 * 1024 * 1024
MAX_PDF_PAGES = 250
MAX_PDF_DOCUMENTS = 10
MAX_SPLIT_RANGES = 20


class PdfToolError(ValueError):
    """Raised when a PDF is invalid, unsafe or outside processing limits."""


@dataclass(frozen=True, slots=True)
class PdfLimits:
    max_input_bytes: int = MAX_PDF_INPUT_BYTES
    max_output_bytes: int = MAX_PDF_OUTPUT_BYTES
    max_pages: int = MAX_PDF_PAGES

    def __post_init__(self) -> None:
        for field_name in ("max_input_bytes", "max_output_bytes", "max_pages"):
            value = getattr(self, field_name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError(f"{field_name} must be a positive integer")


DEFAULT_PDF_LIMITS = PdfLimits()


def _load_pdf(payload: bytes, limits: PdfLimits) -> PdfReader:
    if not isinstance(payload, bytes):
        raise TypeError("PDF payload must be bytes")
    if not 8 <= len(payload) <= limits.max_input_bytes:
        raise PdfToolError("PDF is empty or exceeds the input size limit")
    if not payload.startswith(b"%PDF-"):
        raise PdfToolError("Input does not start with a PDF signature")
    try:
        reader = PdfReader(BytesIO(payload), strict=True)
        if reader.is_encrypted:
            raise PdfToolError("Encrypted PDFs are not supported")
        page_count = len(reader.pages)
        if not 1 <= page_count <= limits.max_pages:
            raise PdfToolError("PDF page count is outside the supported range")

        root = reader.trailer["/Root"].get_object()
        if any(key in root for key in ("/OpenAction", "/AA")):
            raise PdfToolError("PDF contains automatic actions and is not accepted")
        names = root.get("/Names")
        if names is not None:
            names = names.get_object()
            if "/JavaScript" in names or "/EmbeddedFiles" in names:
                raise PdfToolError("PDF contains active scripts or embedded files")
        return reader
    except PdfToolError:
        raise
    except Exception as exc:  # pypdf raises several parser-specific exception types
        raise PdfToolError("PDF structure is malformed or unsupported") from exc


class _LimitedBytesIO(BytesIO):
    def __init__(self, maximum_bytes: int) -> None:
        super().__init__()
        self._maximum_bytes = maximum_bytes

    def write(self, value: bytes) -> int:
        current_view = super().getbuffer()
        try:
            current_length = current_view.nbytes
        finally:
            current_view.release()
        end_position = self.tell() + len(value)
        if max(current_length, end_position) > self._maximum_bytes:
            raise PdfToolError("Generated PDF exceeds the output size limit")
        return super().write(value)


def _write_pdf(writer: PdfWriter, limits: PdfLimits) -> bytes:
    output = _LimitedBytesIO(limits.max_output_bytes)
    try:
        writer.write(output)
    except PdfToolError:
        raise
    except Exception as exc:
        raise PdfToolError("PDF output could not be created") from exc
    result = output.getvalue()
    if not result.startswith(b"%PDF-") or len(result) > limits.max_output_bytes:
        raise PdfToolError("Generated PDF is invalid or exceeds the output size limit")
    return result


def merge_pdfs(
    documents: Iterable[bytes],
    *,
    limits: PdfLimits = DEFAULT_PDF_LIMITS,
) -> bytes:
    """Merge 2–10 validated PDFs in memory; source paths are never accessed."""
    if isinstance(documents, (bytes, bytearray, str)):
        raise TypeError("PDF merge expects an iterable of PDF byte payloads")
    items: list[bytes] = []
    try:
        for payload in documents:
            if len(items) >= MAX_PDF_DOCUMENTS:
                raise PdfToolError("PDF merge accepts at most 10 documents")
            items.append(payload)
    except TypeError as exc:
        raise TypeError("PDF merge expects an iterable of PDF byte payloads") from exc
    if not 2 <= len(items) <= MAX_PDF_DOCUMENTS:
        raise PdfToolError("PDF merge requires between 2 and 10 documents")

    writer = PdfWriter()
    total_pages = 0
    total_input_bytes = 0
    for payload in items:
        if not isinstance(payload, bytes):
            raise TypeError("PDF document payloads must be bytes")
        total_input_bytes += len(payload)
        if total_input_bytes > limits.max_output_bytes:
            raise PdfToolError("Combined PDF inputs exceed the total byte limit")
        reader = _load_pdf(payload, limits)
        total_pages += len(reader.pages)
        if total_pages > limits.max_pages:
            raise PdfToolError("Merged PDF exceeds the total page limit")
        for page in reader.pages:
            writer.add_page(page)
    return _write_pdf(writer, limits)


def split_pdf(
    payload: bytes,
    ranges: Iterable[tuple[int, int]],
    *,
    limits: PdfLimits = DEFAULT_PDF_LIMITS,
) -> tuple[bytes, ...]:
    """Split a PDF into zero-based, half-open page ranges (for example (0, 3))."""
    reader = _load_pdf(payload, limits)
    requested: list[tuple[int, int]] = []
    try:
        for page_range in ranges:
            if len(requested) >= MAX_SPLIT_RANGES:
                raise PdfToolError("PDF split accepts at most 20 page ranges")
            requested.append(page_range)
    except TypeError as exc:
        raise TypeError("PDF split ranges must be iterable") from exc
    if not 1 <= len(requested) <= MAX_SPLIT_RANGES:
        raise PdfToolError("PDF split requires between 1 and 20 page ranges")

    outputs: list[bytes] = []
    total_output_bytes = 0
    for page_range in requested:
        if (
            not isinstance(page_range, tuple)
            or len(page_range) != 2
            or any(isinstance(value, bool) or not isinstance(value, int) for value in page_range)
        ):
            raise ValueError("Each PDF page range must be a pair of integers")
        start, end = page_range
        if not 0 <= start < end <= len(reader.pages):
            raise PdfToolError("PDF page range is outside the document")
        writer = PdfWriter()
        for page_index in range(start, end):
            writer.add_page(reader.pages[page_index])
        part = _write_pdf(writer, limits)
        total_output_bytes += len(part)
        if total_output_bytes > limits.max_output_bytes:
            raise PdfToolError("Combined split outputs exceed the total byte limit")
        outputs.append(part)
    return tuple(outputs)


def compress_pdf(
    payload: bytes,
    *,
    limits: PdfLimits = DEFAULT_PDF_LIMITS,
) -> bytes:
    """Re-encode content streams with Flate compression; output may not always shrink."""
    reader = _load_pdf(payload, limits)
    writer = PdfWriter()
    try:
        for page in reader.pages:
            page.compress_content_streams(level=9)
            writer.add_page(page)
    except Exception as exc:
        raise PdfToolError("PDF content streams could not be compressed") from exc
    return _write_pdf(writer, limits)


MAX_PDF_EXTRACTED_TEXT_CHARS = 12_000


def extract_pdf_text(
    payload: bytes,
    *,
    limits: PdfLimits = DEFAULT_PDF_LIMITS,
    max_chars: int = MAX_PDF_EXTRACTED_TEXT_CHARS,
) -> tuple[str, int]:
    """Extract bounded text from a validated PDF without executing embedded content."""
    if (
        isinstance(max_chars, bool)
        or not isinstance(max_chars, int)
        or not 1 <= max_chars <= MAX_PDF_EXTRACTED_TEXT_CHARS
    ):
        raise ValueError("PDF extraction text limit is invalid")
    reader = _load_pdf(payload, limits)
    page_count = len(reader.pages)
    chunks: list[str] = []
    remaining = max_chars
    for page_number, page in enumerate(reader.pages, start=1):
        if remaining <= 0:
            break
        try:
            extracted = page.extract_text() or ""
        except Exception as exc:
            raise PdfToolError("PDF page text could not be extracted") from exc
        cleaned = "".join(
            character for character in extracted
            if character in "\n\t" or ord(character) >= 32 and ord(character) != 127
        )
        if not cleaned.strip():
            continue
        chunk = f"[صفحهٔ {page_number}]\\n{cleaned.strip()}"
        chunk = chunk[:remaining]
        chunks.append(chunk)
        remaining -= len(chunk) + 2
    return "\\n\\n".join(chunks), page_count
