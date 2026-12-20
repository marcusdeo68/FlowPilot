"""Who a reply goes to, and the exact email saved as a draft (0121a). No network."""

import base64
import email
from email.policy import default

import pytest
from flowpilot_api.reply_mime import (
    MAX_REFERENCES,
    NoReplyAddress,
    build_raw,
    clean_body,
    payload_hash,
    reply_target,
)

MARKER = "0123456789abcdef0123456789abcdef"


def headers(**values):
    return [{"name": k.replace("_", "-"), "value": v} for k, v in values.items()]


def test_reply_to_wins_and_the_difference_is_flagged():
    target = reply_target(
        headers(From="Ana <ana@example.com>", Reply_To="Billing <pay@other.example>", Subject="Hi")
    )
    assert (target.to, target.reply_to_differs, target.subject) == (
        "pay@other.example",
        True,
        "Re: Hi",
    )
    same = reply_target(headers(From="ana@Example.COM", Reply_To="<ana@example.com>"))
    assert (same.to, same.reply_to_differs, same.subject) == ("ana@example.com", False, "Re:")


@pytest.mark.parametrize(
    "sender",
    [
        "a@x.example, b@y.example",
        "team: a@x.example, b@y.example;",
        '"a@x.example" <b@y.example>, c@z.example',
        "<a@x.example> <b@y.example>",
        "ana@example.com\r\nBcc: eve@evil.example",
        "ana\u2028@example.com",
        "not an address",
        "ana@localhost",
        "ana..b@example.com",
        "ä@example.com",
        "",
    ],
)
def test_anything_but_one_plain_address_is_refused(sender):
    with pytest.raises(NoReplyAddress):
        reply_target(headers(From=sender))


def test_a_display_name_never_becomes_the_recipient():
    assert reply_target(headers(From='"boss@company.example" <eve@evil.example>')).to == (
        "eve@evil.example"
    )


def test_duplicate_or_missing_headers_are_refused():
    with pytest.raises(NoReplyAddress):
        reply_target(headers(From="a@x.example") + headers(From="b@y.example"))
    with pytest.raises(NoReplyAddress):
        reply_target(headers(Subject="No sender"))


def test_threading_headers_keep_only_message_ids_and_the_newest():
    old = " ".join(f"<{n:040}@mail.example>" for n in range(100))
    target = reply_target(
        headers(
            From="ana@example.com",
            Subject="RE: Plans\r\nBcc: x@y.example",
            Message_ID="<new@mail.example>",
            References=old + " garbage <bad id@x> ",
        )
    )
    assert target.subject == "RE: Plans Bcc: x@y.example"
    assert target.in_reply_to == "<new@mail.example>"
    assert len(target.references) <= MAX_REFERENCES
    assert target.references.endswith("<new@mail.example>")
    assert "<bad id@x>" not in target.references and "garbage" not in target.references


def test_the_draft_holds_exactly_the_approved_content():
    target = reply_target(
        headers(From="Ana <ana@example.com>", Subject="Plans", Message_ID="<m1@mail.example>")
    )
    body = "Thanks!\nBcc: eve@evil.example\n\nÄ ✓"
    raw = build_raw(target, body, MARKER)
    parsed = email.message_from_bytes(base64.urlsafe_b64decode(raw), policy=default)
    assert parsed["To"] == "ana@example.com" and parsed["Subject"] == "Re: Plans"
    assert parsed["In-Reply-To"] == "<m1@mail.example>"
    assert parsed["Message-ID"] == f"<{MARKER}@flowpilot.invalid>"
    assert parsed["From"] is None and parsed["Bcc"] is None and parsed["Cc"] is None
    assert parsed.get_content().replace("\r\n", "\n").rstrip("\n") == body


@pytest.mark.parametrize("body", ["a\x00b", "x" * 5_001, "\ud800"])
def test_unsafe_bodies_are_refused(body):
    with pytest.raises(ValueError):
        clean_body(body)


def test_the_hash_changes_with_every_part_and_the_version():
    target = reply_target(headers(From="ana@example.com", Subject="Plans"))
    base = {"account": "me@example.com", "target": target, "body": "Hi", "thread_id": "t1"}
    first = payload_hash(**base, version=1)
    assert first == payload_hash(**base, version=1)
    assert (
        len(
            {
                first,
                payload_hash(**base, version=2),
                payload_hash(**(base | {"body": "Hi!"}), version=1),
                payload_hash(**(base | {"thread_id": "t2"}), version=1),
                payload_hash(**(base | {"account": "you@example.com"}), version=1),
            }
        )
        == 5
    )


def test_a_very_long_subject_is_cut_not_refused():
    target = reply_target(headers(From="ana@example.com", Subject="x" * 10_000))
    assert target.subject.startswith("Re: x") and len(target.subject) <= 250
