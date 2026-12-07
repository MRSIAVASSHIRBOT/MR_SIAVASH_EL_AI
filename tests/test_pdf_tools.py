from io import BytesIO

import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DictionaryObject, NameObject, TextStringObject

from el_ai.telegram.pdf_tools import (
    PdfLimits,
    PdfToolError,
    compress_pdf,
    merge_pdfs,
    split_pdf,
)


def _make_pdf(page_count: int = 1) -> bytes:
    writer = PdfWriter()
    for _ in range(page_count):
        writer.add_blank_page(width=300, height=400)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def _page_count(payload: bytes) -> int:
    return len(PdfReader(BytesIO(payload), strict=True).pages)


def test_merge_two_pdfs_preserves_all_pages():
    merged = merge_pdfs((_make_pdf(2), _make_pdf(3)))
    assert _page_count(merged) == 5
    assert merged.startswith(b"%PDF-")


def test_split_uses_zero_based_half_open_page_ranges():
    source = _make_pdf(6)
    first, second = split_pdf(source, ((0, 2), (2, 6)))
    assert _page_count(first) == 2
    assert _page_count(second) == 4


def test_compress_returns_a_valid_pdf():
    source = _make_pdf(3)
    result = compress_pdf(source)
    assert result.startswith(b"%PDF-")
    assert _page_count(result) == 3


def test_encrypted_pdf_is_rejected():
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.encrypt("secret")
    output = BytesIO()
    writer.write(output)
    with pytest.raises(PdfToolError, match="Encrypted"):
        compress_pdf(output.getvalue())


def test_pdf_active_action_and_embedded_file_names_are_rejected():
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    action = DictionaryObject()
    action[NameObject("/S")] = NameObject("/JavaScript")
    action[NameObject("/JS")] = TextStringObject("app.alert('active')")
    writer._root_object[NameObject("/OpenAction")] = writer._add_object(action)
    output = BytesIO()
    writer.write(output)
    with pytest.raises(PdfToolError, match="automatic actions"):
        compress_pdf(output.getvalue())


def test_invalid_pdf_signature_and_truncated_data_are_rejected():
    with pytest.raises(PdfToolError):
        compress_pdf(b"not a PDF")
    with pytest.raises(PdfToolError):
        merge_pdfs((b"%PDF-1.7", _make_pdf()))


def test_pdf_input_and_page_limits_are_enforced():
    tiny_limits = PdfLimits(max_input_bytes=1_000_000, max_output_bytes=1_000_000, max_pages=2)
    with pytest.raises(PdfToolError, match="input size"):
        compress_pdf(_make_pdf(), limits=PdfLimits(max_input_bytes=7))
    with pytest.raises(PdfToolError, match="page limit"):
        merge_pdfs((_make_pdf(2), _make_pdf(1)), limits=tiny_limits)


@pytest.mark.parametrize("ranges", [(), ((0, 0),), ((-1, 1),), ((0, 99),), ((True, 2),)])
def test_invalid_split_ranges_are_rejected(ranges):
    with pytest.raises((PdfToolError, ValueError)):
        split_pdf(_make_pdf(3), ranges)


def test_merge_rejects_too_many_or_too_few_documents():
    with pytest.raises(PdfToolError):
        merge_pdfs((_make_pdf(),))
    with pytest.raises(PdfToolError):
        merge_pdfs(tuple(_make_pdf() for _ in range(11)))


def test_extract_pdf_text_is_bounded_and_reports_page_numbers(monkeypatch):
    from types import SimpleNamespace
    from el_ai.telegram import pdf_tools

    class FakePage:
        def __init__(self, value):
            self.value = value

        def extract_text(self):
            return self.value

    fake_reader = SimpleNamespace(
        pages=[FakePage("صفحه اول"), FakePage("صفحه دوم"), FakePage("صفحه سوم")]
    )
    monkeypatch.setattr(pdf_tools, "_load_pdf", lambda _payload, _limits: fake_reader)

    text, page_count = pdf_tools.extract_pdf_text(b"%PDF-1.7", max_chars=22)
    assert page_count == 3
    assert "[صفحهٔ 1]" in text
    assert len(text) <= 22

    with pytest.raises(ValueError, match="text limit"):
        pdf_tools.extract_pdf_text(b"%PDF-1.7", max_chars=12_001)
