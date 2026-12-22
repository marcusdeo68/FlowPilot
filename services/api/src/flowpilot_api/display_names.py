"""The name a person may choose for the workspaces they share (0140).

Names are neither unique nor checked, so the ID code beside a name tells people apart.
These rules keep out text that reorders its surroundings or reads as markup, an address, an
emoji or an ID code. Invisible characters are kept only where a script spells names with
them: one joiner inside a word, and a variant selector on a letter that can take one. Two
names can therefore still look the same. Refusing a real name is worse than allowing an odd
one.
"""

import re
import unicodedata
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

MAX_NAME = 100
INVALID_NAME = (
    f"Use a name of 1 to {MAX_NAME} characters: letters, numbers, spaces and name punctuation. "
    "Email addresses, links, brackets, symbols and emoji are not allowed."
)
# Invisible, but part of the spelling inside a Persian or Sinhala word. A run counts as one.
_JOINERS = "\u200c\u200d"
_JOINER_RUN = re.compile(f"([{_JOINERS}])[{_JOINERS}]+")
# Also invisible: they pick a form of the letter before them, so they count only there. Kanji
# in Japanese names, dotted Khamti and Phags-pa letters, and Mongolian letters and vowels.
_VARIANTS = re.compile(
    "(?<=[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U0003ffff])"
    "[\ufe00-\ufe02\U000e0100-\U000e01ef]"
    "|(?<=[\u1000-\u109f\ua840-\ua873\uaa60-\uaa7f])\ufe00"
    "|(?<=[\u1820-\u1878\u1880-\u18aa])(?:[\u180b-\u180d\u180f]\u180e?|\u180e)"
)
# Invisible direction hints that some keyboards add. Overrides are refused instead.
_DIRECTION_MARKS = dict.fromkeys(map(ord, "\u200e\u200f\u061c"))
_ASCII_PUNCTUATION = " .,'\"`-/!"
_OTHER_KINDS = ("Pd", "Pi", "Pf", "Po", "Zs")
# Letters and marks that are drawn as nothing or as blank space.
_BLANK = re.compile(
    "[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\ufe00-\ufe0f"
    "\U00013441\U00013442\U000e0100-\U000e01ef]"
)
_ID_CODE = re.compile(r"(?=[a-f]*[0-9])[0-9a-f]{8}")
_MAX_MARKS = 8  # Burmese needs five on one letter; a tall stack would cover other rows.


def _allowed(ch: str) -> bool:
    if ch.isascii():
        return ch.isalnum() or ch in _ASCII_PUNCTUATION
    kind = unicodedata.category(ch)
    # "Me" marks draw a circle or a keycap around the character before them.
    return ch in _JOINERS or (
        not _BLANK.match(ch) and kind != "Me" and (kind[0] in "LMN" or kind in _OTHER_KINDS)
    )


def clean_display_name(value: str) -> str:
    """The name to store, or ValueError with a fixed text that never repeats the input."""
    # NFC, not NFKC: NFKC takes Thai and Lao vowels apart. The compatibility form is only
    # looked at, so a fullwidth "@" or ID code is still found.
    typed = unicodedata.normalize("NFC", value.translate(_DIRECTION_MARKS))
    plain = unicodedata.normalize("NFKC", typed)
    words = (word.strip(_JOINERS) for word in _JOINER_RUN.sub(r"\1", typed).split())
    name = " ".join(word for word in words if word)
    kinds = "".join(unicodedata.category(ch)[0] for ch in name if ch not in _JOINERS)
    visible = "".join(ch for ch in plain.lower() if unicodedata.category(ch)[0] not in "CM")
    if (
        not all(map(_allowed, _VARIANTS.sub("", plain)))
        # NFKC spells some emoji and symbols out as letters, so look at the typed text too.
        or any(unicodedata.category(ch) == "So" for ch in typed)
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
