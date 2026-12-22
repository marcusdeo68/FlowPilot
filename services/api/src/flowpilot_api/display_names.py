"""The name a person may choose for the workspaces they share (0140).

Names are neither unique nor checked, so the ID code beside a name tells people apart.
These rules only keep out text that is invisible, reorders its surroundings, or reads as
markup, an address or an ID code. Refusing a real name is worse than allowing an odd one.
"""

import re
import unicodedata
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

MAX_NAME = 100
INVALID_NAME = (
    f"Use a name of 1 to {MAX_NAME} characters: letters, numbers, spaces and name punctuation. "
    "Email addresses, links, brackets and emoji are not allowed."
)
# Invisible, but part of the spelling inside a Persian, Sinhala or Mongolian word.
_JOINERS = "\u200c\u200d\u180e"
# Invisible direction hints that some keyboards add. Overrides are refused instead.
_DIRECTION_MARKS = dict.fromkeys(map(ord, "\u200e\u200f\u061c"))
_ASCII_PUNCTUATION = " .,'\"`-/!"
_OTHER_KINDS = ("Pd", "Pi", "Pf", "Po", "Zs")
# Letters that look like blank space.
_BLANK_LETTERS = "\u115f\u1160\U00013441\U00013442"
_ID_CODE = re.compile(r"(?=[a-f]*[0-9])[0-9a-f]{8}")
_MAX_MARKS = 8  # Burmese needs five on one letter; a tall stack would cover other rows.


def _allowed(ch: str) -> bool:
    if ch.isascii():
        return ch.isalnum() or ch in _ASCII_PUNCTUATION
    kind = unicodedata.category(ch)
    return ch in _JOINERS or (
        ch not in _BLANK_LETTERS and (kind[0] in "LMN" or kind in _OTHER_KINDS)
    )


def clean_display_name(value: str) -> str:
    """The name to store, or ValueError with a fixed text that never repeats the input."""
    # NFC, not NFKC: NFKC takes Thai and Lao vowels apart. The compatibility form is only
    # looked at, so a fullwidth "@" or ID code is still found.
    typed = unicodedata.normalize("NFC", value.translate(_DIRECTION_MARKS))
    plain = unicodedata.normalize("NFKC", typed)
    words = (word.strip(_JOINERS) for word in typed.split())
    name = " ".join(word for word in words if word)
    kinds = "".join(unicodedata.category(ch)[0] for ch in name if ch not in _JOINERS)
    visible = "".join(ch for ch in plain.lower() if unicodedata.category(ch)[0] not in "CM")
    if (
        not all(map(_allowed, plain))
        or not any(kind in "LN" for kind in kinds)
        or len(name) > MAX_NAME
        or "M" * (_MAX_MARKS + 1) in kinds
        or _ID_CODE.search(visible)
    ):
        raise ValueError(INVALID_NAME)
    return name


class NameChange(BaseModel):
    """``None`` clears the name."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)
    # Bounded before cleaning, with room for accents typed as separate characters.
    name: Annotated[str, Field(max_length=4 * MAX_NAME), AfterValidator(clean_display_name)] | None
