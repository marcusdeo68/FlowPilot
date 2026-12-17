"""The Slack adapter and text reduction, with no network (0118)."""

import base64
import json
import socket
import time
from urllib.parse import parse_qs

import httpx2
import pytest
from flowpilot_api.slack_client import (
    MAX_SMALL_RESPONSE,
    HttpSlackClient,
    SlackRateLimited,
    SlackRejected,
    SlackTokenDead,
    SlackTooLarge,
    SlackUnavailable,
)
from flowpilot_api.slack_text import plain, reduce_item, to_source

SECRET = "synthetic-slack-secret"
TOKEN = "synthetic-user-token"
GRANT = {
    "ok": True,
    "app_id": "A0TEST",
    "authed_user": {
        "id": "U0ME",
        "scope": "identify,reactions:read",
        "access_token": TOKEN,
        "token_type": "user",
    },
    "team": {"id": "T0TEST", "name": "Test Team"},
    "enterprise": None,
    "is_enterprise_install": False,
}


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("A test tried to open a network connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


def client_with(answer, status=200):
    seen = []

    def handle(request):
        seen.append(request)
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, bytes):
            return httpx2.Response(status, content=answer)
        return httpx2.Response(status, json=answer)

    return HttpSlackClient("1.2", SECRET, transport=httpx2.MockTransport(handle)), seen


def item(text="Book the room", *, name="inbox_tray", users=("U0ME",), **changes):
    message = {
        "type": "message",
        "user": "U0OTHER",
        "ts": "1797335057.693629",
        "text": text,
        "permalink": "https://test-team.slack.com/archives/C0ONE/p1797335057693629",
        "reactions": [{"name": name, "users": list(users), "count": len(users)}],
    }
    return {"type": "message", "channel": "C0ONE", "message": message | changes}


def test_code_exchange_keeps_the_secret_in_the_header():
    client, seen = client_with(GRANT)
    grant = client.exchange_code("code", "https://app.example/cb")
    assert (grant.token, grant.user_id, grant.team_id) == (TOKEN, "U0ME", "T0TEST")
    assert grant.scopes == {"identify", "reactions:read"}
    assert TOKEN not in repr(grant) and SECRET not in repr(client)
    request = seen[0]
    assert str(request.url) == "https://slack.com/api/oauth.v2.access"
    basic = base64.b64decode(request.headers["authorization"].removeprefix("Basic ")).decode()
    assert basic == "1.2:" + SECRET
    assert parse_qs(request.content.decode()) == {
        "code": ["code"],
        "redirect_uri": ["https://app.example/cb"],
    }


@pytest.mark.parametrize(
    "change",
    [
        {"access_token": "bot-token"},
        {"is_enterprise_install": True},
        {"team": None},
        {"team": {"id": "bad", "name": "x"}},
        {"authed_user": {"id": "U0ME"}},
        {"authed_user": GRANT["authed_user"] | {"token_type": "bot"}},
        {"authed_user": GRANT["authed_user"] | {"refresh_token": "r"}},
        {"authed_user": GRANT["authed_user"] | {"access_token": "a b"}},
    ],
)
def test_an_unexpected_grant_is_refused(change):
    client, _ = client_with(GRANT | change)
    with pytest.raises(SlackRejected):
        client.exchange_code("code", "https://app.example/cb")


@pytest.mark.parametrize(
    "answer,status,error",
    [
        ({"ok": False, "error": "token_revoked"}, 200, SlackTokenDead),
        ({"ok": False, "error": "account_inactive"}, 200, SlackTokenDead),
        # These have other causes too, and a removal deletes data.
        ({"ok": False, "error": "invalid_auth"}, 200, SlackRejected),
        ({"ok": False, "error": "not_authed"}, 200, SlackRejected),
        ({"ok": False, "error": "token_expired"}, 200, SlackRejected),
        ({"ok": False, "error": "access_denied"}, 200, SlackRejected),
        ({"ok": False, "error": "ratelimited"}, 200, SlackRateLimited),
        ({"ok": False, "error": "internal_error"}, 200, SlackUnavailable),
        ({"ok": False, "error": "missing_scope"}, 200, SlackRejected),
        ({"ok": False, "error": ["token_revoked"]}, 200, SlackRejected),
        ({"ok": "true", "items": []}, 200, SlackRejected),
        ({"items": []}, 200, SlackRejected),
        ({}, 429, SlackRateLimited),
        ({}, 503, SlackUnavailable),
        ({"ok": True}, 302, SlackRejected),
        (b"[]", 200, SlackRejected),
        (b"not json", 200, SlackRejected),
        (b'{"ok":false,"ok":true}', 200, SlackRejected),
        ({"ok": True, "items": {}}, 200, SlackRejected),
        ({"ok": True, "items": ["x"]}, 200, SlackRejected),
        ({"ok": True, "items": [{}] * 6}, 200, SlackRejected),
        (
            {"ok": True, "items": [], "response_metadata": {"next_cursor": "a b"}},
            200,
            SlackRejected,
        ),
        ({"ok": True, "items": [], "response_metadata": []}, 200, None),
        ({"ok": True, "items": [], "response_metadata": [1]}, 200, SlackRejected),
        (httpx2.ReadTimeout("secret detail"), 200, SlackUnavailable),
        (httpx2.ConnectError("secret detail"), 200, SlackUnavailable),
    ],
)
def test_every_answer_is_checked(answer, status, error):
    client, _ = client_with(answer, status)
    if error is None:
        assert client.reactions(TOKEN, None, 5).items == ()
        return
    with pytest.raises(error) as caught:
        client.reactions(TOKEN, None, 5)
    assert type(caught.value) is error
    assert "secret" not in str(caught.value) and TOKEN not in str(caught.value)


def test_reactions_sends_only_a_cursor_and_limit():
    page = {"ok": True, "items": [item()], "response_metadata": {"next_cursor": "bmV4dA=="}}
    client, seen = client_with(page)
    assert client.reactions(TOKEN, None, 20).next_cursor == "bmV4dA=="
    client.reactions(TOKEN, "bmV4dA==", 20)
    assert [dict(r.url.params) for r in seen] == [
        {"limit": "20"},
        {"limit": "20", "cursor": "bmV4dA=="},
    ]
    assert all(r.method == "GET" and r.url.path == "/api/reactions.list" for r in seen)
    assert seen[0].headers["authorization"] == "Bearer " + TOKEN


def test_the_last_page_has_an_empty_cursor():
    client, _ = client_with({"ok": True, "items": [], "response_metadata": {"next_cursor": ""}})
    assert client.reactions(TOKEN, None, 20).next_cursor is None


def test_an_oversized_answer_stops_early():
    client, _ = client_with(b"x" * (MAX_SMALL_RESPONSE + 1))
    with pytest.raises(SlackTooLarge):
        client.identity(TOKEN)


@pytest.mark.parametrize(
    "answer,status,gone",
    [
        ({"ok": True, "revoked": True}, 200, True),
        ({"ok": True, "revoked": False}, 200, False),
        ({"ok": False, "error": "token_revoked"}, 200, True),
        ({"ok": False, "error": "other"}, 200, False),
        ({}, 500, False),
    ],
)
def test_revoke_reports_only_what_slack_confirmed(answer, status, gone):
    assert client_with(answer, status)[0].revoke(TOKEN) is gone


@pytest.mark.parametrize(
    "raw,expected",
    [
        # As returned by Slack in the live check of 2026-12-15.
        (
            "please review the &lt;plan&gt; &amp; budget <https://example.com/doc> *bold*",
            "please review the <plan> & budget https://example.com/doc *bold*",
        ),
        ("<@U0OTHER> and <@U0OTHER|ana> agreed", "@someone and @someone agreed"),
        ("in <#C0ONE|general> or <#C0TWO>", "in #general or #channel"),
        ("<!here> <!subteam^S0|@design> <!subteam^S0>", "@here @design @group"),
        ("<!date^1797335057^{date}|Dec 15>", "Dec 15"),
        (
            "<!date^1797335057^{date}^https://evil.example/|https://bank.example/>",
            "https://bank.example/ (https://evil.example/)",
        ),
        (
            "<https://evil.example|" + "a" * 5000 + ">",
            "a" * 100 + "… (https://evil.example)",
        ),
        (
            "<https://evil.example|https://bank.example>",
            "https://bank.example (https://evil.example)",
        ),
        ("<mailto:a@example.com|a@example.com>", "a@example.com"),
        ("&lt;@U0OTHER&gt;", "<@U0OTHER>"),  # Typed by the author, not a mention.
        ("&amp;lt;", "&lt;"),  # Unescaped once only.
        ("a \u202eb\x00c <", "a bc <"),
    ],
)
def test_slack_markup_becomes_plain_text(raw, expected):
    assert plain(raw) == expected


def test_a_marked_message_becomes_a_source():
    message = reduce_item(item("Book the room\nby Friday"), "U0ME")
    assert message is not None
    assert to_source(message) == {
        "reference": "slack:C0ONE:1797335057.693629",
        "summary": "Book the room by Friday",
        "excerpt": "Slack message\nSent: 2026-12-15 11:44 UTC\n"
        "Link: https://test-team.slack.com/archives/C0ONE/p1797335057693629\n\n"
        "Book the room\nby Friday",
    }


@pytest.mark.parametrize(
    "value",
    [
        item(name="+1"),
        item(users=["U0OTHER"]),  # Someone else marked it.
        item(reactions=None),
        item(reactions=[None, {"name": "inbox_tray"}]),
        item(ts="1797335057"),
        item(ts=None),
        item() | {"channel": "../x"},
        item() | {"type": "file"},
        {"type": "message", "channel": "C0ONE"},
        {},
    ],
)
def test_anything_else_is_left_alone(value):
    assert reduce_item(value, "U0ME") is None


def test_missing_text_bad_links_and_long_text_still_fit():
    empty = reduce_item(item(None, permalink="https://evil.example/"), "U0ME")
    assert empty is not None
    source = to_source(empty)
    assert source["summary"] == "Slack message without text"
    assert "Link:" not in source["excerpt"] and "no text" in source["excerpt"]
    long = reduce_item(item("word " * 5000), "U0ME")
    assert long is not None
    source = to_source(long)
    assert len(source["excerpt"]) <= 2000 and source["excerpt"].endswith("(Shortened on import.)")
    assert len(source["summary"]) <= 200


@pytest.mark.parametrize("unit", ["<", "<a", "<|", "&lt;", "<@U0", "|>", "<!date^"])
def test_hostile_text_finishes_quickly(unit):
    started = time.perf_counter()
    plain(unit * 1_000_000)
    assert time.perf_counter() - started < 5


def test_the_live_shape_parses():
    raw = json.loads(json.dumps(item(blocks=[{"type": "rich_text"}], team="T0TEST")))
    assert reduce_item(raw, "U0ME") is not None
