import pytest

from app.services.phone import normalize_phone


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("08031234567", "08031234567"),
        ("0803 123 4567", "08031234567"),
        ("0803-123-4567", "08031234567"),
        ("  08031234567  ", "08031234567"),
        ("0803 123-4567", "08031234567"),
    ],
)
def test_valid_numbers_are_normalized(raw, expected):
    assert normalize_phone(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "0803123456",        # 10 digits
        "080312345678",      # 12 digits
        "",                  # empty
        "   ",               # blank
        "+2348031234567",    # international format
        "0803(123)4567",     # unsupported characters
        "0803.123.4567",
        "0803123456a",       # letters
        "\u0660\u0668\u0660\u0663\u0661\u0662\u0663\u0664\u0665\u0666\u0667",  # non ASCII digits
        "0803\u00a0123\u00a04567",  # non breaking spaces
    ],
)
def test_invalid_numbers_are_rejected(raw):
    with pytest.raises(ValueError):
        normalize_phone(raw)
