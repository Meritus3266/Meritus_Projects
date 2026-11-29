import re

_ALLOWED = re.compile(r"^[0-9 \-]+$")
_MESSAGE = "Phone number must contain exactly 11 digits (spaces and hyphens are allowed)"


def normalize_phone(raw: str) -> str:
    """Return the 11 digit form of a phone number or raise ValueError.

    Only ASCII digits, spaces and hyphens are accepted. Anything else, such as a
    plus sign or letters, is rejected. This is a format check only; it does not
    prove the number exists.
    """
    text = raw.strip()
    if not text or not _ALLOWED.match(text):
        raise ValueError(_MESSAGE)
    digits = re.sub(r"[ \-]", "", text)
    if len(digits) != 11:
        raise ValueError(_MESSAGE)
    return digits
