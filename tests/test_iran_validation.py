import pytest

from el_ai.iran.validation import is_valid_iranian_national_id, normalize_digits


@pytest.mark.parametrize(
    "value",
    [
        "0000000019",
        "0000000027",
        "0000000035",
        "0000000043",
        "0000000051",
    ],
)
def test_national_id_checksum_accepts_valid_examples(value):
    assert is_valid_iranian_national_id(value)


@pytest.mark.parametrize(
    "value",
    [
        "0000000018",
        "0000000028",
        "0000000000",
        "1111111111",
        "123456789",
        "12345678901",
        "۱۲۳۴۵۶۷۸۹x",
        "",
    ],
)
def test_national_id_checksum_rejects_invalid_values(value):
    assert not is_valid_iranian_national_id(value)


def test_national_id_checksum_accepts_persian_and_arabic_indic_digits():
    assert normalize_digits("۰۰۰۰۰۰۰۰۱۹") == "0000000019"
    assert normalize_digits("٠٠٠٠٠٠٠٠١٩") == "0000000019"
    assert is_valid_iranian_national_id("۰۰۰۰۰۰۰۰۱۹")


def test_normalize_digits_rejects_non_text():
    with pytest.raises(TypeError):
        normalize_digits(1234567890)
