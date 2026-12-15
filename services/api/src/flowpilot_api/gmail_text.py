"""Reduce one untrusted Gmail message to short plain text (0113).

Pure functions with no I/O. HTML is converted to text and then thrown away: no tag,
attribute, link target or remote image survives. Every loop and buffer is bounded,
so a hostile message can waste only a small, fixed amount of work.
"""

import base64
import binascii
import codecs
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from email.errors import MessageError
from email.header import decode_header, make_header
from email.message import Message
from html import unescape
from typing import Any

SUMMARY_MAX = 200  # The task title limit, so a suggestion can start from the subject.
EXCERPT_MAX = 2000  # The source_items.excerpt limit.
MAX_DEPTH = 12
MAX_PARTS = 200
MAX_HEADERS = 200
MAX_PART_BYTES = 1_048_576
MAX_TEXT_CHARS = 262_144
SHORTENED = "\n[Shortened by FlowPilot]"
NO_TEXT = "(This email has no readable text.)"
TOO_LARGE = "(This email was too large to import its text.)"
_BLOCKS = frozenset(
    ["br", "p", "div", "li", "tr", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6"]
)
_HIDDEN = frozenset(["head", "title", "template", "noscript", "svg"])
# Any other start tag ends an unclosed <head>, as in a browser.
_HEAD_TAGS = frozenset(
    ["head", "title", "meta", "link", "base", "style", "script", "template", "noscript"]
)
# Inside these, only their own end tag is markup.
_RAW_END = {n: re.compile(rf"</{n}(?=[\s/>])", re.IGNORECASE) for n in ("script", "style")}
_TAG_NAME = re.compile(r"[a-zA-Z][^\s/>]{0,39}")
# One attribute, or the ``>`` that ends the tag (group 1, or 3 after an empty ``=``).
# Group 2 opens a quoted value. An unquoted value is taken whole, so a quote inside it
# is only text. The spaces are HTML's, not Unicode's.
_ATTRIBUTE = re.compile(
    r"""[ \t\n\f\r/]*(?:(>)|=?[^ \t\n\f\r/>=]*"""
    r"""(?:[ \t\n\f\r]*=[ \t\n\f\r]*(?:(["'])|(>)|[^ \t\n\f\r>]*))?)"""
)
_COMMENT_END = re.compile(r"--!?>")
_MARKUP_END = re.compile(">")
# No character has a number this long, and Python refuses to parse a much longer one.
_HUGE_REFERENCE = re.compile(r"&#(?:[0-9]{8,}|[xX][0-9a-fA-F]{7,});?")
# Text codecs that no email uses as a charset. Decoding punycode is also very slow.
_NOT_CHARSETS = frozenset(["idna", "punycode", "raw_unicode_escape", "undefined", "unicode_escape"])
_ENCODED_WORDS = re.compile(
    r"=\?[^?\s]{1,40}\?[bBqQ]\?[^?\s]*\?=(?:\s+=\?[^?\s]{1,40}\?[bBqQ]\?[^?\s]*\?=)*"
)
# Zero-width and direction controls can hide text or make it read differently.
_INVISIBLE = re.compile("[\u00ad\u200b\u200e\u200f\u202a-\u202e\u2060-\u2069\ufeff]")


@dataclass(frozen=True)
class EmailText:
    subject: str
    sender: str
    sent_at: str
    body: str


def clean(value: str) -> str:
    """Plain, storable text: no controls, surrogates, direction overrides or NUL."""
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    value = _INVISIBLE.sub("", value)
    value = "".join(c for c in value if c in "\n\t" or unicodedata.category(c) not in ("Cc", "Cs"))
    value = "\n".join(line.rstrip() for line in value.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", value).strip()


def _line(value: str, limit: int) -> str:
    return " ".join(clean(value[: limit * 8]).split())[:limit].strip()


def _visible(value: str) -> str:
    """Text between tags. Source line breaks are only spaces; block tags make the lines."""
    return re.sub(r"\s+", " ", unescape(_HUGE_REFERENCE.sub("\ufffd", value)))


def _tag_end(html: str, position: int) -> int:
    """Just after the ``>`` that closes a tag, skipping quoted values; -1 if none does."""
    while position < len(html):
        found = _ATTRIBUTE.match(html, position)
        assert found is not None  # Every part is optional.
        position = found.end()
        if found[1] or found[3]:
            return position
        if found[2]:
            position = html.find(found[2], position) + 1
            if position == 0:
                break
    return -1


def html_to_text(html: str) -> str:
    """The text a reader would see, scanned once from start to end.

    Python's own HTMLParser takes time that grows with the square of some hostile
    inputs in many patch releases. Here every search either moves forward or ends the
    scan, so the work is proportional to the length. Like a browser, an unfinished
    tag or comment hides everything after it.
    """
    html = html[:MAX_TEXT_CHARS]
    out: list[str] = []
    hidden, position = "", 0
    while position < len(html):
        start = html.find("<", position)
        value = html[position : start if start >= 0 else len(html)]
        if value and not hidden:
            out.append(_visible(value))
        if start < 0:
            break
        closing = html.startswith("</", start)
        tag = _TAG_NAME.match(html, start + 1 + closing)
        if tag is None:
            if closing or html.startswith(("<!", "<?"), start):
                end = _COMMENT_END if html.startswith("<!--", start) else _MARKUP_END
                stop = end.search(html, start + 2)
                if stop is None:
                    break
                position = stop.end()
            else:  # A plain less-than sign.
                if not hidden:
                    out.append("<")
                position = start + 1
            continue
        name = tag.group().lower()
        position = _tag_end(html, tag.end())
        if position < 0:
            break
        if closing:
            if name == hidden:
                hidden = ""
        else:
            if name == "body" or (hidden == "head" and name not in _HEAD_TAGS):
                hidden = ""  # An unclosed <head> must not swallow the message.
            if name in _RAW_END:
                stop = _RAW_END[name].search(html, position)
                if stop is None:
                    break
                position = stop.start()
            elif name in _HIDDEN and not hidden and html[position - 2] != "/":
                hidden = name
        if name in _BLOCKS and not hidden:
            out.append("\n")
    return clean("\n".join(line.strip() for line in "".join(out).split("\n")))


def _headers(part: Mapping[str, Any]) -> dict[str, str]:
    """The first value of each header, by lower-case name."""
    found: dict[str, str] = {}
    headers = part.get("headers")
    for item in headers[:MAX_HEADERS] if isinstance(headers, list) else []:
        if isinstance(item, dict):
            name, value = item.get("name"), item.get("value")
            if isinstance(name, str) and isinstance(value, str):
                found.setdefault(name.lower(), value[:8192])
    return found


def _decoded_words(match: re.Match[str]) -> str:
    try:
        return str(make_header(decode_header(match.group())))
    except (MessageError, ValueError, LookupError):
        return match.group()


def _decoded_header(value: str) -> str:
    """Decode encoded words (RFC 2047) and leave any other text exactly as it is."""
    return _ENCODED_WORDS.sub(_decoded_words, value)


def _charset(headers: Mapping[str, str]) -> str:
    message = Message()
    try:
        # Python's parameter parser is slow on long values, and no real one is this long.
        content_type = headers.get("content-type", "")[:300]
        message["Content-Type"] = re.sub(r"[\r\n]+", " ", content_type)
        return (message.get_content_charset() or "utf-8").lower()
    except (MessageError, ValueError, LookupError):
        return "utf-8"


def _part_text(part: Mapping[str, Any], headers: Mapping[str, str]) -> str | None:
    body = part.get("body")
    data = body.get("data") if isinstance(body, dict) else None
    if not isinstance(data, str) or not data:
        return None
    try:
        data = data[: MAX_PART_BYTES * 4 // 3 // 4 * 4].rstrip("=")
        raw = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
    except (binascii.Error, ValueError):
        return None
    charset = _charset(headers)
    try:
        if codecs.lookup(charset).name.replace("-", "_") in _NOT_CHARSETS:
            charset = "utf-8"
    except (LookupError, ValueError):
        charset = "utf-8"
    # Valid UTF-8 is almost never another 8-bit charset, so it wins over a wrong
    # label. These few encodings are plain ASCII bytes or contain NULs, so it cannot.
    if not charset.startswith(("iso-2022", "hz", "utf-16", "utf-32")):
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            pass
    try:
        return raw.decode(charset, errors="replace")
    except (LookupError, UnicodeError):
        return raw.decode("utf-8", errors="replace")


def _body(payload: Mapping[str, Any]) -> str:
    """The first readable text/plain part, or else the first text/html part as text."""
    stack: list[tuple[Any, int]] = [(payload, 0)]
    seen, html = 0, ""
    while stack and seen < MAX_PARTS:
        part, depth = stack.pop()
        seen += 1
        if not isinstance(part, dict):
            continue
        headers = _headers(part)
        content = part.get("body")
        if (
            part.get("filename")
            or (isinstance(content, dict) and content.get("attachmentId"))
            or headers.get("content-disposition", "").strip().lower().startswith("attachment")
        ):
            continue
        kind = part.get("mimeType")
        if kind == "text/plain":
            value = clean((_part_text(part, headers) or "")[:MAX_TEXT_CHARS])
            if value:
                return value
        elif kind == "text/html" and not html:
            html = html_to_text(_part_text(part, headers) or "")
        children = part.get("parts")
        if isinstance(children, list) and depth < MAX_DEPTH:
            stack.extend((child, depth + 1) for child in reversed(children[:MAX_PARTS]))
    return html


def _sent_at(message: Mapping[str, Any], headers: Mapping[str, str]) -> str:
    value = message.get("internalDate")
    # Thirteen digits of milliseconds reach the year 2286, which every platform accepts.
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,13}", value):
        return datetime.fromtimestamp(int(value) / 1000, UTC).strftime("%Y-%m-%d %H:%M UTC")
    return _line(_decoded_header(headers.get("date", "")), 100)


def reduce_message(message: Mapping[str, Any], *, too_large: bool = False) -> EmailText:
    payload = message.get("payload")
    payload = payload if isinstance(payload, dict) else {}
    headers = _headers(payload)
    return EmailText(
        subject=_line(_decoded_header(headers.get("subject", "")), SUMMARY_MAX) or "(no subject)",
        sender=_line(_decoded_header(headers.get("from", "")), 200) or "(unknown sender)",
        sent_at=_sent_at(message, headers) or "(unknown date)",
        body=TOO_LARGE if too_large else _body(payload) or NO_TEXT,
    )


def to_source(message_id: str, email: EmailText) -> dict[str, str]:
    """The private source fields for one email, within the stored limits."""
    excerpt = (
        f"From: {email.sender}\nDate: {email.sent_at}\nSubject: {email.subject}\n\n{email.body}"
    )
    if len(excerpt) > EXCERPT_MAX:
        excerpt = excerpt[: EXCERPT_MAX - len(SHORTENED)].rstrip() + SHORTENED
    return {"reference": f"gmail:{message_id}", "summary": email.subject, "excerpt": excerpt}
