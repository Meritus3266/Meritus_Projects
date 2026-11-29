import pytest

from app.services.passwords import generate_temporary_password

AMBIGUOUS = set("0Oo1lI")


def test_default_length_and_allowed_characters():
    password = generate_temporary_password()
    assert len(password) == 14
    assert password.isalnum() and password.isascii()
    assert not AMBIGUOUS & set(password)


def test_every_password_mixes_upper_lower_and_digit():
    for _ in range(2000):
        password = generate_temporary_password()
        assert any(c.isupper() for c in password)
        assert any(c.islower() for c in password)
        assert any(c.isdigit() for c in password)


def test_passwords_are_not_repeated():
    assert len({generate_temporary_password() for _ in range(2000)}) == 2000


def test_custom_length_is_respected():
    assert len(generate_temporary_password(20)) == 20


def test_too_short_is_refused():
    with pytest.raises(ValueError):
        generate_temporary_password(9)
