import secrets

# No look alike characters (0 O o, 1 l I) so a password read out loud or copied by hand survives.
_UPPER = "ABCDEFGHJKLMNPQRSTUVWXYZ"
_LOWER = "abcdefghijkmnpqrstuvwxyz"
_DIGITS = "23456789"
_ALL = _UPPER + _LOWER + _DIGITS


def generate_temporary_password(length: int = 14) -> str:
    """A random password with at least one upper case letter, lower case letter and digit."""
    if length < 10:
        raise ValueError("a temporary password needs at least 10 characters")
    chars = [secrets.choice(_UPPER), secrets.choice(_LOWER), secrets.choice(_DIGITS)]
    chars += [secrets.choice(_ALL) for _ in range(length - 3)]
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)
