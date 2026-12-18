"""Who a reply goes to, and the exact email saved as a Gmail draft (0121a).

The recipient and thread come from the original email's headers in Gmail, never from
the person's text or a model. Everything here is pure, so it is tested without Gmail.
"""

import base64
import hashlib
import json
import re
from dataclasses import dataclass
from email.headerregistry import Address
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import getaddresses

MAX_BODY = 5_000  # Fits the 64 KB request cap in worst-case JSON (0069).
MAX_SUBJECT = 250
MAX_REFERENCES = 2_000
_MESSAGE_ID = re.compile(r"<[\x21-\x3b\x3d\x3f-\x7e]{1,250}>")  # No spaces, < or >.
_LOCAL = re.compile(r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~.-]{1,64}")
_DOMAIN = re.compile(r"(?=.{1,253}$)([A-Za-z0-9-]{1,63}\.)+[A-Za-z]{2,63}")
_CONTROL = re.compile(r"[\x00-\x1f\x7f\u2028\u2029]")


class NoReplyAddress(ValueError):
    """The email does not name exactly one plain address to reply to."""


@dataclass(frozen=True)
class ReplyTarget:
    to: str
    reply_to_differs: bool
    subject: str
    in_reply_to: str | None
    references: str


def _header(headers: list[dict], name: str, limit: int = 4000) -> str | None:
    found = [h.get("value") for h in headers if str(h.get("name", "")).lower() == name.lower()]
    if len(found) > 1:
        raise NoReplyAddress(f"duplicate {name}")
    value = found[0] if found else None
    if value is not None and (not isinstance(value, str) or len(value) > limit):
        raise NoReplyAddress(f"invalid {name}")
    return value


def _address(value: str) -> str:
    """One plain ASCII address, or the error. Display names are dropped."""
    # A group ends with ";". Two "<" would make the display name the attacker's choice.
    if _CONTROL.search(value) or ";" in value or value.count("<") > 1:
        raise NoReplyAddress("group or control character")
    pairs = getaddresses([value])
    if len(pairs) != 1:
        raise NoReplyAddress("not exactly one address")
    address = pairs[0][1]
    local, at, domain = address.rpartition("@")
    if not at or not _LOCAL.fullmatch(local) or not _DOMAIN.fullmatch(domain):
        raise NoReplyAddress("not a plain address")
    if local.startswith(".") or local.endswith(".") or ".." in local:
        raise NoReplyAddress("not a plain address")
    return f"{local}@{domain.lower()}"


def _ids(value: str | None) -> list[str]:
    return _MESSAGE_ID.findall(value or "")


def reply_target(headers: list[dict]) -> ReplyTarget:
    """Reply-To if present, otherwise From; ``Re:`` subject; threading headers."""
    sender = _header(headers, "From")
    reply_to = _header(headers, "Reply-To")
    if sender is None and reply_to is None:
        raise NoReplyAddress("no sender")
    to = _address(reply_to if reply_to is not None else sender or "")
    try:
        differs = reply_to is not None and (sender is None or _address(sender) != to)
    except NoReplyAddress:
        differs = True
    subject = " ".join(_CONTROL.sub(" ", _header(headers, "Subject", 128 * 1024) or "").split())
    if not subject.lower().startswith("re:"):
        subject = "Re: " + subject if subject else "Re:"
    subject = subject[:MAX_SUBJECT].rstrip()
    own = _ids(_header(headers, "Message-ID"))
    in_reply_to = own[0] if len(own) == 1 else None
    # Long threads have long References; the response cap bounds them.
    chain = _ids(_header(headers, "References", 128 * 1024)) + (
        [in_reply_to] if in_reply_to else []
    )
    references = " ".join(chain)
    while len(references) > MAX_REFERENCES:  # Keep the newest.
        chain = chain[1:]
        references = " ".join(chain)
    return ReplyTarget(to, differs, subject, in_reply_to, references)


def clean_body(body: str) -> str:
    """Normalise line ends; refuse NUL, lone surrogates and oversized text."""
    body = body.replace("\r\n", "\n").replace("\r", "\n")
    if "\x00" in body or len(body) > MAX_BODY:
        raise ValueError("Invalid body")
    body.encode("utf-8")  # Raises on a lone surrogate.
    return body


def build_raw(target: ReplyTarget, body: str, marker: str) -> str:
    """The draft as base64url MIME. No From: Gmail uses the connected account."""
    message = EmailMessage(policy=SMTP)
    local, _, domain = target.to.rpartition("@")
    message["To"] = Address(addr_spec=f"{local}@{domain}")
    message["Subject"] = target.subject
    if target.in_reply_to:
        message["In-Reply-To"] = target.in_reply_to
    if target.references:
        message["References"] = target.references
    # Finds this draft again after a lost answer (see reply_drafts.verify).
    message["Message-ID"] = f"<{marker}@flowpilot.invalid>"
    message.set_content(clean_body(body), charset="utf-8")
    return base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")


def payload_hash(
    *, account: str, target: ReplyTarget, body: str, thread_id: str, version: int
) -> str:
    """What an approval binds to: everything that would reach Gmail, and the version."""
    canonical = json.dumps(
        {
            "account": account,
            "to": target.to,
            "subject": target.subject,
            "body": body,
            "thread_id": thread_id,
            "in_reply_to": target.in_reply_to,
            "references": target.references,
            "version": version,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
