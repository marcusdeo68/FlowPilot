"""Turn one Slack reaction into the private source fields (0118). Pure functions.

A message counts only if this person put the 📥 reaction on it. Slack's markup becomes
plain text: other people are never named, and a link always shows where it goes.
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from flowpilot_api.plain_text import clean, one_line

MARK = "inbox_tray"
SUMMARY_MAX = 200
EXCERPT_MAX = 2000
RAW_MAX = 20_000  # Far more than is kept; bounds the work on a hostile message.
LABEL_MAX = 100  # A longer label could push the real address out of the kept text.
SHORTENED = "\n(Shortened on import.)"
NO_TEXT = "(This message has no text.)"
_CHANNEL = re.compile(r"[CDG][A-Z0-9]{2,30}")
_TS = re.compile(r"([0-9]{10})\.[0-9]{6}")
_PERMALINK = re.compile(r"https://[a-z0-9-]{1,80}(?:\.enterprise)?\.slack\.com/[!-~]{1,500}")
_MARKUP = re.compile(r"<([^<>]+)>")
_ENTITY = re.compile(r"&(lt|gt|amp);")
_ENTITIES = {"lt": "<", "gt": ">", "amp": "&"}


@dataclass(frozen=True)
class SlackMessage:
    channel: str
    ts: str
    text: str
    sent_at: str
    link: str | None


def is_marked(message: dict[str, Any], user_id: str) -> bool:
    """Whether this person, not only someone else, marked the message."""
    reactions = message.get("reactions")
    return isinstance(reactions, list) and any(
        isinstance(r, dict)
        and r.get("name") == MARK
        and isinstance(r.get("users"), list)
        and user_id in r["users"]
        for r in reactions
    )


def _label(label: str) -> str:
    return label if len(label) <= LABEL_MAX else label[:LABEL_MAX] + "…"


def _markup(match: re.Match[str]) -> str:
    target, separator, label = match[1].partition("|")
    if target.startswith("@"):
        return "@someone"
    if target.startswith("#"):
        return "#" + (label or "channel")
    if target.startswith("!"):
        if target in ("!here", "!channel", "!everyone"):
            return "@" + target[1:]
        # A date can carry a link after its time and format.
        parts = target.split("^", 3)
        if parts[0] == "!date" and len(parts) == 4:
            return f"{_label(label or 'date')} ({parts[3]})"
        return label or "@group"  # A group's handle, or a date's readable form.
    if not separator or label == target or target == "mailto:" + label:
        return label or target
    return f"{_label(label)} ({target})"


def plain(value: str) -> str:
    # Markup first: an escaped "&lt;" is text that the author typed, never markup.
    value = _MARKUP.sub(_markup, value[:RAW_MAX])
    return clean(_ENTITY.sub(lambda m: _ENTITIES[m[1]], value))


def reduce_item(item: dict[str, Any], user_id: str) -> SlackMessage | None:
    """The marked message in one ``reactions.list`` item, or None if there is none."""
    message, channel = item.get("message"), item.get("channel")
    if item.get("type") != "message" or not isinstance(message, dict):
        return None  # A file or a file comment.
    if not is_marked(message, user_id):
        return None
    ts, text, link = message.get("ts"), message.get("text"), message.get("permalink")
    if not isinstance(channel, str) or not _CHANNEL.fullmatch(channel):
        return None
    found = _TS.fullmatch(ts) if isinstance(ts, str) else None
    if not isinstance(ts, str) or found is None:
        return None
    return SlackMessage(
        channel=channel,
        ts=ts,
        text=plain(text) if isinstance(text, str) else "",
        sent_at=datetime.fromtimestamp(int(found[1]), UTC).strftime("%Y-%m-%d %H:%M UTC"),
        # A direct message has no link.
        link=link if isinstance(link, str) and _PERMALINK.fullmatch(link) else None,
    )


def to_source(message: SlackMessage) -> dict[str, str]:
    """The private source fields for one message, within the stored limits."""
    head = f"Slack message\nSent: {message.sent_at}\n"
    if message.link is not None:
        head += f"Link: {message.link}\n"
    excerpt = f"{head}\n{message.text or NO_TEXT}"
    if len(excerpt) > EXCERPT_MAX:
        excerpt = excerpt[: EXCERPT_MAX - len(SHORTENED)].rstrip() + SHORTENED
    return {
        "reference": f"slack:{message.channel}:{message.ts}",
        "summary": one_line(message.text, SUMMARY_MAX) or "Slack message without text",
        "excerpt": excerpt,
    }
