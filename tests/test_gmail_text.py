"""Reducing an untrusted Gmail message to plain text (0113). Pure, no database."""

import base64
import time

import pytest
from flowpilot_api.gmail_text import (
    EXCERPT_MAX,
    MAX_DEPTH,
    MAX_PART_BYTES,
    NO_TEXT,
    SHORTENED,
    SUMMARY_MAX,
    TOO_LARGE,
    clean,
    html_to_text,
    reduce_message,
    to_source,
)


def part(kind, content: bytes | str = "", *, charset="utf-8", padded=False, **extra):
    raw = content if isinstance(content, bytes) else content.encode(charset)
    data = base64.urlsafe_b64encode(raw).decode()
    return {
        "mimeType": kind,
        "headers": [{"name": "Content-Type", "value": f"{kind}; charset={charset}"}],
        "body": {"data": data if padded else data.rstrip("="), "size": len(raw)},
    } | extra


def multi(kind, *parts):
    return {"mimeType": f"multipart/{kind}", "body": {"size": 0}, "parts": list(parts)}


def message(payload, **headers):
    named = {"Subject": "Hello", "From": "Ana <ana@example.com>"} | headers
    payload = dict(payload)
    payload["headers"] = [
        {"name": k, "value": v} for k, v in named.items() if v is not None
    ] + payload.get("headers", [])
    return {"id": "18c0ffee", "internalDate": "1765700000000", "payload": payload}


def body(payload):
    return reduce_message(message(payload)).body


def test_a_simple_message_becomes_one_private_source():
    email = reduce_message(message(part("text/plain", "Please send the report.\r\nThanks")))
    assert to_source("18c0ffee", email) == {
        "reference": "gmail:18c0ffee",
        "summary": "Hello",
        "excerpt": "From: Ana <ana@example.com>\nDate: 2025-12-14 08:13 UTC\nSubject: Hello\n\n"
        "Please send the report.\nThanks",
    }


def test_plain_text_wins_wherever_it_sits_and_html_is_the_fallback():
    html = part("text/html", "<p>rich</p>")
    assert body(multi("alternative", html, part("text/plain", "plain"))) == "plain"
    assert body(multi("mixed", multi("related", html))) == "rich"
    assert body(multi("alternative", part("text/plain", " \n "), html)) == "rich"
    nested = {"mimeType": "message/rfc822", "body": {}, "parts": [part("text/plain", "fwd")]}
    assert body(multi("mixed", nested)) == "fwd"


def test_html_keeps_only_visible_text():
    html = """<!doctype html><html><head><title>T</title><style>p{color:red}</style>
      <body><script>alert('x')</script><p onclick="evil()">Hi&nbsp;<b>Ana</b> &amp; Bo</p>
      <a href="https://evil.example/track">Open
      invoice</a><img src="https://evil.example/pixel.gif" alt="pixel"><br>Line 2
      <svg><text>drawn</text></svg><noscript>no</noscript><template>t</template></body></html>"""
    assert html_to_text(html) == "Hi Ana & Bo\nOpen invoice\nLine 2"
    # An escaped tag is text the sender typed; it stays text and is never rendered.
    assert html_to_text("&lt;img src=x&gt;") == "<img src=x>"


@pytest.mark.parametrize(
    ("html", "expected"),
    [
        ("1 < 2 && 3 > 2", "1 < 2 && 3 > 2"),
        ('<a title="a > b" href=it\'s>link</a> after', "link after"),
        # A quote or equals sign inside an unquoted value is part of that value.
        ("Hi<a href=https://shop.example/find?name='>order</a> Pay", "Hiorder Pay"),
        ('a<a href=/x?a="b=1>b</a><p title = "c > d" hidden data-x=>e', "ab\ne"),
        ("a<a =' x/ =\"=b>c</a>d<a b='c'd=\">\">e", "acde"),
        ("<!-- no --!>a<!-->b<!--[if mso]>no<![endif]-->c<![if !mso]>d<![endif]></>e", "abcde"),
        ("<script>if (a</b) '<p>'</SCRIPT >yes<style/>no</style>!", "yes!"),
        ("<head><title>no</title><meta charset=utf-8></head>yes", "yes"),
        ("<head><title>no</title><body>yes", "yes"),
        ("<head><title>a <b>no</b> tag</title></head>yes", "yes"),
        ("<svg><title/></svg><p>yes</p>", "yes"),
        ("one<script\u00a0x>two", "onetwo"),
        # A browser ends an unclosed <head> at the first element that cannot be in one.
        ("<html><head><title>no</title><style>p{}</style><p>Dear Ana</p></html>", "Dear Ana"),
        ("<head><meta charset=utf-8><div>one</div></head><title>no</title>two", "one\ntwo"),
        ("<svg/>yes<svg><p>no</p></svg><p>too</p>", "yes\ntoo"),
        ("&#x41;&#66;&amp;&nope; &#0;", "AB&&nope; \ufffd"),
        # Like a browser, unfinished markup hides the rest.
        ("yes<!-- no", "yes"),
        ("yes<a href='no>no", "yes"),
        ("yes<script>no", "yes"),
    ],
)
def test_html_edge_cases(html, expected):
    assert html_to_text(html) == expected


def test_attachments_are_never_read():
    secret = "attached"
    for extra in (
        {"filename": "notes.txt"},
        {"body": {"attachmentId": "A1", "data": base64.urlsafe_b64encode(b"attached").decode()}},
        {"headers": [{"name": "content-disposition", "value": ' Attachment; filename="a"'}]},
    ):
        attached = part("text/plain", secret) | extra
        assert body(multi("mixed", attached)) == NO_TEXT
        assert body(multi("mixed", attached, part("text/plain", "real"))) == "real"


@pytest.mark.parametrize(
    ("content", "charset", "expected"),
    [
        ("café".encode("latin-1"), "latin-1", "café"),
        ("café".encode(), "latin-1", "café"),  # Already converted to UTF-8 under an old label.
        ("café".encode("utf-16"), "utf-16", "café"),
        ("日本".encode("iso-2022-jp"), "iso-2022-jp", "日本"),
        ("café".encode("latin-1"), "no-such-charset", "caf\ufffd"),
        ("café".encode("latin-1"), "base64", "caf\ufffd"),  # A codec, but not a text one.
        ("café".encode("latin-1"), "unicode-escape", "caf\ufffd"),  # Text, but not a charset.
    ],
)
def test_charsets(content, charset, expected):
    assert body(part("text/plain", content, charset=charset)) == expected


def test_malformed_structures_never_raise():
    for payload in (
        {},
        {"mimeType": 5, "headers": "x", "body": [], "parts": {}},
        {"mimeType": "text/plain", "body": {"data": "A"}},
        {"mimeType": "text/plain", "body": {"data": 7}},
        {"mimeType": "text/plain", "body": {"data": "é"}},
        multi("mixed", None, "text", 3, [], {"parts": [None]}),
        {"headers": [None, {"name": 1, "value": "x"}, {"name": "Subject"}]},
    ):
        assert reduce_message({"payload": payload}).body == NO_TEXT
    empty = reduce_message({"internalDate": "soon", "payload": []})
    assert (empty.subject, empty.sender, empty.sent_at) == (
        "(no subject)",
        "(unknown sender)",
        "(unknown date)",
    )
    padded = part("text/plain", "four", padded=True)
    assert body(padded) == "four"


def test_depth_and_part_limits_stop_the_walk():
    deep = part("text/plain", "deep")
    for _ in range(MAX_DEPTH + 1):
        deep = multi("mixed", deep)
    assert body(deep) == NO_TEXT
    many = [part("application/pdf") for _ in range(5000)]
    assert body(multi("mixed", *many, part("text/plain", "late"))) == NO_TEXT


HOSTILE = [
    *("<", "<p>", "<div ", "<a b='", "<a b=", "<a =  ", "</", "</svg", "</svg>", "<svg>"),
    *("<!", "<!-", "<!--", "<!---", "<?", "<![CDATA[", "<script>", "<style></styl", "</script"),
    *("=", "= ", "='' ", "a= ", "a=b'", 'a="" ', "<a b=c' ", '<a =">'),
    *("&", "&#", "&#9", "&#x", "&a", "9", " ", "\n", "\xa0", "-", "'"),
]


@pytest.mark.parametrize("prefix", ["", "&#", "<!--", "<script>", "<a ", "<svg><head>"])
@pytest.mark.parametrize("unit", HOSTILE)
def test_hostile_html_finishes_quickly(unit, prefix):
    """Every Python patch release must pass: some have a slow HTMLParser."""
    started = time.perf_counter()
    body(part("text/html", prefix + unit * (MAX_PART_BYTES // len(unit))))
    assert time.perf_counter() - started < 5


def test_a_slow_or_unknown_codec_is_never_used():
    started = time.perf_counter()
    for charset in ("punycode", "idna", "x" * 5000):
        payload = part("text/plain", b"\xff" + b"a-b9" * 200_000)
        payload["headers"][0]["value"] = f"text/plain; charset={charset}"
        assert body(payload).startswith("\ufffda-b9")
    assert time.perf_counter() - started < 5


def test_long_content_types_are_cheap():
    crafted = []
    for n in range(199):
        item = part("text/plain", " ")  # No text, so every part is read.
        item["headers"][0]["value"] = f"text/plain; charset=x{n}" + ";" * 8192
        crafted.append(item)
    started = time.perf_counter()
    body(multi("mixed", *crafted))
    assert time.perf_counter() - started < 5


def test_controls_and_direction_overrides_are_removed():
    assert clean("a\x00b\x07\x9bc\ud800d\u202ee\u2066f\u200bg\ufeff") == "abcdefg"
    assert clean("one  \r\ntwo\r\n\r\n\r\n\r\nthree\t4\n") == "one\ntwo\n\nthree\t4"
    to_source("1", reduce_message(message(part("text/plain", "\\ud800"), Subject="x\ud800")))[
        "summary"
    ].encode()


def test_headers_are_decoded_bounded_and_single_line():
    email = reduce_message(
        message(
            part("text/plain", "x"),
            Subject="=?utf-8?B?Q2Fmw6k=?=\r\n  Friday\u202e",
            From="=?bad-charset?Q?x?= <a@example.com>",
        )
    )
    assert email.subject == "Café Friday"
    mixed = message(part("text/plain", "x"), Subject="日本 =?utf-8?Q?caf=C3=A9?= \\u0041")
    assert reduce_message(mixed).subject == "日本 café \\u0041"
    assert "a@example.com" in email.sender and "\n" not in email.sender
    long = reduce_message(message(part("text/plain", "x"), Subject="s" * 5000))
    assert len(long.subject) == SUMMARY_MAX
    fallback = message(part("text/plain", "x"), Date="Mon, 1 Dec 2025 10:00:00 +0000")
    for invalid in (None, 5, "-1", "9" * 14, "9" * 40):
        fallback["internalDate"] = invalid
        assert reduce_message(fallback).sent_at == "Mon, 1 Dec 2025 10:00:00 +0000"


def test_the_excerpt_is_cut_to_the_stored_limit_and_never_blank():
    source = to_source("1", reduce_message(message(part("text/plain", "word " * 1000))))
    assert len(source["excerpt"]) <= EXCERPT_MAX and source["excerpt"].endswith(SHORTENED)
    blank = to_source("1", reduce_message(message(part("text/plain", "\u200b"), Subject=" ")))
    assert blank["summary"] == "(no subject)" and blank["excerpt"].endswith(NO_TEXT)
    large = reduce_message(message({"mimeType": "text/plain"}), too_large=True)
    assert large.subject == "Hello" and large.body == TOO_LARGE
