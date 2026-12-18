"""The Gmail drafts client against a mock transport (0121a). No network."""

import base64
import json

import httpx2
import pytest
from flowpilot_api.gmail_draft_client import (
    DraftRefused,
    DraftUncertain,
    HttpGmailDraftClient,
)
from flowpilot_api.google_client import (
    GMAIL_API,
    GoogleRejected,
    GoogleUnavailable,
    HttpGoogleClient,
)

CLIENT_ID = "123-synthetic.apps.googleusercontent.com"
RAW = base64.urlsafe_b64encode(b"To: ana@example.com\r\n\r\nHi").decode()


def client_with(handler, cls=HttpGmailDraftClient):
    seen = []

    def record(request):
        seen.append(request)
        return handler(request)

    return cls(CLIENT_ID, "synthetic-secret", transport=httpx2.MockTransport(record)), seen


def answer(status, body=None, **kwargs):
    return lambda request: httpx2.Response(status, json=body, **kwargs)


def test_create_posts_the_raw_message_into_the_thread_and_reads_ids():
    client, seen = client_with(
        answer(200, {"id": "r-123", "message": {"id": "m1", "threadId": "t1"}})
    )
    created = client.create_draft("ya29.synthetic", RAW, "t1")
    assert (created.draft_id, created.message_id, created.thread_id) == ("r-123", "m1", "t1")
    (request,) = seen
    assert request.method == "POST" and str(request.url).startswith(GMAIL_API + "/drafts?")
    assert request.headers["authorization"] == "Bearer ya29.synthetic"
    assert json.loads(request.content) == {"message": {"raw": RAW, "threadId": "t1"}}
    assert "send" not in str(request.url)


@pytest.mark.parametrize("status", [400, 401, 403, 404, 429])
def test_a_refusal_means_nothing_was_created(status):
    client, _ = client_with(answer(status, {"error": {"message": "secret detail"}}))
    with pytest.raises(DraftRefused) as error:
        client.create_draft("ya29.synthetic", RAW, "t1")
    assert "secret detail" not in str(error.value)


@pytest.mark.parametrize(
    "handler",
    [
        answer(500),
        answer(503),
        answer(200, {"id": "r 1", "message": {"id": "m1", "threadId": "t1"}}),
        answer(200, {"id": "r-1"}),
        lambda request: httpx2.Response(200, content=b"not json"),
        lambda request: httpx2.Response(200, content=b"x" * 20_000),
    ],
)
def test_no_usable_answer_means_it_may_exist(handler):
    client, _ = client_with(handler)
    with pytest.raises(DraftUncertain):
        client.create_draft("ya29.synthetic", RAW, "t1")


def test_a_connection_error_is_uncertain_and_redirects_are_not_followed():
    def fail(request):
        raise httpx2.ConnectError("down")

    client, _ = client_with(fail)
    with pytest.raises(DraftUncertain):
        client.create_draft("ya29.synthetic", RAW, "t1")
    moved, seen = client_with(answer(302, headers={"Location": "https://evil.example/"}))
    with pytest.raises(DraftRefused):
        moved.create_draft("ya29.synthetic", RAW, "t1")
    assert len(seen) == 1


def test_bad_input_is_refused_before_any_request():
    client, seen = client_with(answer(200, {}))
    for raw, thread in (("x" * 70_000, "t1"), (RAW, "t/1"), (RAW, "")):
        with pytest.raises(DraftRefused):
            client.create_draft("ya29.synthetic", raw, thread)
    assert seen == []


def test_list_and_read_a_draft_header():
    def handler(request):
        if request.url.path.endswith("/drafts"):
            return httpx2.Response(
                200,
                json={
                    "drafts": [{"id": "r-1", "message": {"id": "m1", "threadId": "t1"}}],
                    "nextPageToken": "p2",
                },
            )
        return httpx2.Response(
            200,
            json={
                "id": "r-1",
                "message": {"payload": {"headers": [{"name": "Message-Id", "value": "<x@y>"}]}},
            },
        )

    client, seen = client_with(handler)
    page = client.list_drafts("ya29.synthetic", None)
    assert [d.draft_id for d in page.drafts] == ["r-1"] and page.next_page_token == "p2"
    assert client.draft_message_id("ya29.synthetic", "r-1") == "<x@y>"
    assert all(r.method == "GET" for r in seen)
    assert seen[0].url.params["includeSpamTrash"] == "true"  # Trashed drafts count.


@pytest.mark.parametrize("status", [401, 500])
def test_listing_failures_are_not_mistaken_for_an_empty_mailbox(status):
    client, _ = client_with(answer(status))
    with pytest.raises((GoogleUnavailable, GoogleRejected)):
        client.list_drafts("ya29.synthetic", None)


def test_reply_headers_ask_only_for_the_reply_headers():
    def handler(request):
        return httpx2.Response(
            200,
            json={
                "id": "m1",
                "threadId": "t9",
                "payload": {"headers": [{"name": "From", "value": "ana@example.com"}]},
            },
        )

    client, seen = client_with(handler, HttpGoogleClient)
    found = client.reply_headers("ya29.synthetic", "m1")
    assert found.thread_id == "t9" and found.headers[0]["value"] == "ana@example.com"
    params = seen[0].url.params
    assert params["format"] == "metadata"
    assert params.get_list("metadataHeaders") == [
        "From",
        "Reply-To",
        "Subject",
        "Message-ID",
        "References",
    ]
    wrong, _ = client_with(
        answer(200, {"id": "m2", "threadId": "t9", "payload": {}}), HttpGoogleClient
    )
    with pytest.raises(GoogleRejected):
        wrong.reply_headers("ya29.synthetic", "m1")


@pytest.mark.parametrize(
    ("status", "error"), [(400, DraftRefused), (403, DraftRefused), (500, DraftUncertain)]
)
def test_an_unreadable_answer_is_classified_by_its_status(status, error):
    client, _ = client_with(lambda request: httpx2.Response(status, content=b"x" * 20_000))
    with pytest.raises(error):
        client.create_draft("ya29.synthetic", RAW, "t1")
