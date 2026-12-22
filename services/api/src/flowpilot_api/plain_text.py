"""Make text from outside FlowPilot plain and storable (0113). Pure functions."""

import re
import unicodedata

# Zero-width and direction controls can hide text or make it read differently.
_INVISIBLE = re.compile("[\u00ad\u200b\u200e\u200f\u202a-\u202e\u2060-\u2069\ufeff]")


def clean(value: str) -> str:
    """Plain, storable text: no controls, surrogates, direction overrides or NUL."""
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    value = _INVISIBLE.sub("", value)
    value = "".join(c for c in value if c in "\n\t" or unicodedata.category(c) not in ("Cc", "Cs"))
    value = "\n".join(line.rstrip() for line in value.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", value).strip()


def one_line(value: str, limit: int) -> str:
    """``value`` as one line of at most ``limit`` characters; it may be empty."""
    return " ".join(clean(value[: limit * 8]).split())[:limit].strip()
