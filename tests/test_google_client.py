"""The Google adapter against a mock transport. No test here may open a socket (0111)."""

import json
import socket
from urllib.parse import parse_qs

import httpx2
import pytest
from flowpilot_api import google_client
from flowpilot_api.google_client import (
    GMAIL_READONLY,
    GmailLabel,
    GoogleGrantExpired,
    GoogleNotFound,
    GoogleRateLimited,
    GoogleRejected,
    GoogleTooLarge,
    GoogleUnavailable,
    HttpGoogleClient,
    parse_grant,
)

SECRET = "synthetic-client-secret-value"
CLIENT_ID = "123-synthetic.apps.googleusercontent.com"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("A test tried to open a network connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


def client_with(handler):
    seen = []

    def record(request):
        seen.append(request)
        return handler(request)

    return HttpGoogleClient(CLIENT_ID, SECRET, transport=httpx2.MockTransport(record)), seen


GRANT = {
    "access_token": "ya29.synthetic-access",
    "refresh_token": "1//synthetic-refresh",
    "token_type": "Bearer",
    "expires_in": 3599,
    "scope": GMAIL_READONLY,
}


def test_code_exchange_sends_the_exact_form_to_the_fixed_endpoint():
    client, seen = client_with(lambda request: httpx2.Response(200, json=GRANT))
    grant = client.exchange_code("4/code", "v" * 43, "https://app.example/cb")
    assert grant.refresh_token == "1//synthetic-refresh"
    assert grant.scopes == frozenset({GMAIL_READONLY})
    (request,) = seen
    assert request.method == "POST" and str(request.url) == "https://oauth2.googleapis.com/token"
    assert parse_qs(request.content.decode()) == {
        "grant_type": ["authorization_code"],
        "code": ["4/code"],
        "code_verifier": ["v" * 43],
        "redirect_uri": ["https://app.example/cb"],
        "client_id": [CLIENT_ID],
        "client_secret": [SECRET],
    }
    assert "authorization" not in request.headers
    assert SECRET not in repr(client) and SECRET not in repr(grant)
    assert "synthetic-refresh" not in repr(grant)


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (400, GoogleRejected),
        (401, GoogleRejected),
        (429, GoogleUnavailable),
        (503, GoogleUnavailable),
    ],
)
def test_exchange_failures_never_copy_googles_text(status, error):
    body = {"error": "invalid_grant", "error_description": "SECRET-DETAIL"}
    client, _ = client_with(lambda request: httpx2.Response(status, json=body))
    with pytest.raises(error) as caught:
        client.exchange_code("4/code", "v" * 43, "https://app.example/cb")
    assert "SECRET-DETAIL" not in str(caught.value)
    assert caught.value.__context__ is None or caught.value.__suppress_context__


def test_redirects_are_not_followed_and_oversized_bodies_are_refused():
    client, seen = client_with(
        lambda request: httpx2.Response(302, headers={"Location": "https://evil.example/"})
    )
    with pytest.raises(GoogleRejected):
        client.exchange_code("4/code", "v" * 43, "https://app.example/cb")
    assert len(seen) == 1
    big, _ = client_with(lambda request: httpx2.Response(200, content=b" " * (33 * 1024)))
    with pytest.raises(GoogleUnavailable):
        big.exchange_code("4/code", "v" * 43, "https://app.example/cb")


def test_timeouts_and_connection_errors_are_unavailable():
    def timeout(request):
        raise httpx2.ReadTimeout("slow", request=request)

    def broken(request):
        raise httpx2.ConnectError("down", request=request)

    for handler in (timeout, broken):
        client, _ = client_with(handler)
        with pytest.raises(GoogleUnavailable):
            client.exchange_code("4/code", "v" * 43, "https://app.example/cb")


@pytest.mark.parametrize(
    "body",
    [
        b'{"access_token": "a", "access_token": "b", "token_type": "Bearer"}',
        b"[]",
        b'{"token_type": "Bearer"}',
        b'{"access_token": "has space", "token_type": "Bearer"}',
        b'{"access_token": "a", "token_type": "Bearer", "scope": 5}',
        b"not json",
    ],
)
def test_malformed_token_responses_are_rejected(body):
    client, _ = client_with(lambda request: httpx2.Response(200, content=body))
    with pytest.raises(GoogleRejected):
        client.exchange_code("4/code", "v" * 43, "https://app.example/cb")
    with pytest.raises((ValueError, json.JSONDecodeError)):
        parse_grant(body)


def test_profile_reads_only_the_address_with_a_bearer_get():
    client, seen = client_with(
        lambda request: httpx2.Response(
            200, json={"emailAddress": "person@example.com", "messagesTotal": 9}
        )
    )
    assert client.profile("ya29.access") == "person@example.com"
    (request,) = seen
    assert request.method == "GET"
    assert str(request.url) == "https://gmail.googleapis.com/gmail/v1/users/me/profile"
    assert request.headers["authorization"] == "Bearer ya29.access"
    failing, _ = client_with(lambda request: httpx2.Response(403, json={"error": "x"}))
    with pytest.raises(GoogleRejected):
        failing.profile("ya29.access")


def test_revoke_is_best_effort():
    client, seen = client_with(lambda request: httpx2.Response(200))
    assert client.revoke("1//refresh") is True
    (request,) = seen
    assert str(request.url) == "https://oauth2.googleapis.com/revoke"
    assert parse_qs(request.content.decode()) == {"token": ["1//refresh"]}
    assert SECRET not in request.content.decode()
    already, _ = client_with(lambda request: httpx2.Response(400, json={"error": "invalid_token"}))
    assert already.revoke("1//refresh") is True
    for handler in (
        lambda request: httpx2.Response(503),
        lambda request: (_ for _ in ()).throw(httpx2.ConnectError("down", request=request)),
    ):
        down, _ = client_with(handler)
        assert down.revoke("1//refresh") is False


def test_the_adapter_ignores_proxy_settings(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid:1")
    client, seen = client_with(lambda request: httpx2.Response(200, json=GRANT))
    client.exchange_code("4/code", "v" * 43, "https://app.example/cb")
    assert str(seen[0].url).startswith("https://oauth2.googleapis.com/")


def test_refresh_sends_the_exact_form_and_tells_an_expired_grant_apart():
    body = {k: v for k, v in GRANT.items() if k != "refresh_token"}
    client, seen = client_with(lambda request: httpx2.Response(200, json=body))
    grant = client.refresh("1//refresh")
    assert grant.access_token == "ya29.synthetic-access" and grant.refresh_token is None
    (request,) = seen
    assert request.method == "POST" and str(request.url) == "https://oauth2.googleapis.com/token"
    assert parse_qs(request.content.decode()) == {
        "grant_type": ["refresh_token"],
        "refresh_token": ["1//refresh"],
        "client_id": [CLIENT_ID],
        "client_secret": [SECRET],
    }
    for status, answer, error in (
        (400, {"error": "invalid_grant", "error_description": "SECRET-DETAIL"}, GoogleGrantExpired),
        (400, {"error": "invalid_request"}, GoogleRejected),
        (401, {"error": "invalid_client"}, GoogleRejected),
        (401, {"error": "invalid_grant"}, GoogleRejected),
        (302, {}, GoogleRejected),
        (429, {"error": "invalid_grant"}, GoogleUnavailable),
        (500, {}, GoogleUnavailable),
    ):
        failing, _ = client_with(lambda request, s=status, a=answer: httpx2.Response(s, json=a))
        with pytest.raises((GoogleRejected, GoogleUnavailable)) as caught:
            failing.refresh("1//refresh")
        assert type(caught.value) is error and "SECRET" not in str(caught.value)
    broken, _ = client_with(lambda request: httpx2.Response(400, content=b"<html>"))
    with pytest.raises(GoogleRejected) as caught:
        broken.refresh("1//refresh")
    assert type(caught.value) is GoogleRejected


GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"


def query(request):
    return parse_qs(request.url.query.decode())


def test_labels_list_and_get_ask_for_only_the_needed_fields():
    def answer(request):
        path = request.url.path.rpartition("/users/me")[2]
        assert request.method == "GET"
        assert request.headers["authorization"] == "Bearer ya29.access"
        if path == "/labels":
            labels = [
                {"id": "INBOX", "name": "INBOX", "type": "system"},
                {"id": "Label_7", "name": "FlowPilot", "type": "user"},
            ]
            return httpx2.Response(200, json={"labels": labels})
        if path == "/messages":
            if "pageToken" in query(request):
                return httpx2.Response(200, json={})  # Google leaves an empty list out.
            return httpx2.Response(200, json={"messages": [{"id": "a1"}], "nextPageToken": "n+/="})
        return httpx2.Response(200, json={"id": "a1", "internalDate": "1", "payload": {}})

    client, seen = client_with(answer)
    assert client.labels("ya29.access") == [GmailLabel("Label_7", "FlowPilot", "user")]
    page = client.list_messages("ya29.access", "Label_7", None, 500)
    assert page.ids == ("a1",) and page.next_page_token == "n+/="
    assert client.list_messages("ya29.access", "Label_7", "n+/=", 500).ids == ()
    assert client.get_message("ya29.access", "a1")["payload"] == {}
    client.get_message("ya29.access", "a1", headers_only=True)
    listing = {
        "labelIds": ["Label_7"],
        "maxResults": ["500"],
        "includeSpamTrash": ["false"],
        "fields": ["messages/id,nextPageToken"],
    }
    assert [(str(r.url).partition("?")[0], query(r)) for r in seen] == [
        (GMAIL + "/labels", {"fields": ["labels(id,name,type)"]}),
        (GMAIL + "/messages", listing),
        (GMAIL + "/messages", listing | {"pageToken": ["n+/="]}),
        (GMAIL + "/messages/a1", {"format": ["full"], "fields": ["id,internalDate,payload"]}),
        (
            GMAIL + "/messages/a1",
            {
                "format": ["metadata"],
                "metadataHeaders": ["Subject", "From", "Date"],
                "fields": ["id,internalDate,payload/headers"],
            },
        ),
    ]


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (302, GoogleRejected),
        (400, GoogleRejected),
        (401, GoogleUnavailable),
        (403, GoogleRateLimited),
        (404, GoogleNotFound),
        (429, GoogleRateLimited),
        (503, GoogleUnavailable),
    ],
)
def test_gmail_refusals_are_classified_by_status_only(status, error):
    client, seen = client_with(
        lambda request: httpx2.Response(
            status, json={"error": "SECRET-DETAIL"}, headers={"Location": "https://evil.example/"}
        )
    )
    with pytest.raises((GoogleRejected, GoogleUnavailable)) as caught:
        client.get_message("ya29.access", "a1")
    assert type(caught.value) is error and "SECRET" not in str(caught.value)
    assert len(seen) == 1


@pytest.mark.parametrize(
    ("call", "body"),
    [
        ("labels", {"labels": {}}),
        ("labels", {"labels": ["x"]}),
        ("labels", {"labels": [{"id": "../x", "name": "FlowPilot", "type": "user"}]}),
        ("labels", {"labels": [{"id": "L", "name": 5, "type": "user"}]}),
        ("list", {"messages": [{"id": "a/b"}]}),
        ("list", {"messages": [{}]}),
        ("list", {"messages": [{"id": "1"}, {"id": "2"}, {"id": "3"}]}),
        ("list", {"nextPageToken": ""}),
        ("list", {"nextPageToken": "x" * 513}),
        ("get", {"id": "other", "payload": {}}),
        ("get", {"id": "a1"}),
        ("get", []),
    ],
)
def test_malformed_gmail_answers_are_rejected(call, body):
    client, _ = client_with(lambda request: httpx2.Response(200, json=body))
    with pytest.raises(GoogleRejected):
        if call == "labels":
            client.labels("t")
        elif call == "list":
            client.list_messages("t", "Label_7", None, 2)
        else:
            client.get_message("t", "a1")


def test_an_oversized_message_is_told_apart_and_a_slow_one_is_cut_off(monkeypatch):
    size = google_client.MAX_MESSAGE_RESPONSE + 1
    client, _ = client_with(lambda request: httpx2.Response(200, content=b" " * size))
    with pytest.raises(GoogleTooLarge):
        client.get_message("ya29.access", "a1")
    monkeypatch.setattr(google_client, "TOTAL_SECONDS", -1.0)
    slow, _ = client_with(lambda request: httpx2.Response(200, json={"id": "a1", "payload": {}}))
    with pytest.raises(GoogleUnavailable) as caught:
        slow.get_message("ya29.access", "a1")
    assert str(caught.value) == "timeout"
